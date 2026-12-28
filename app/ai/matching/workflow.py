"""Explicit matching flow. Sensitive context stays in memory; only safe stage metadata is persisted."""

import json
import re
import time
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import delete, select

from app.ai.ai_settings import AiSettings
from app.ai.cache import job_hash, model_hash, resume_hash_of
from app.ai.config.service import ModelConfigService
from app.ai.jd.fetcher import fetch_jd
from app.ai.llm.client import LlmCallError
from app.ai.models import AiMatchRunRow, CallKind, FailureKind
from app.ai.privacy import (
    EMAIL_PATTERN,
    PHONE_PATTERN,
    prepare_jd_for_send,
    prepare_resume_for_send,
)
from app.ai.prompts import build_match_messages
from app.ai.repositories import AiMatchCacheRepository, ModelConfigRepository
from app.config import settings


class MatchState(TypedDict, total=False):
    result: dict
    raw: str
    parsed: tuple[int, str] | None
    failure: str
    repairs: int
    llm_calls: int
    cache_hit: bool
    stages: list[dict]


class MatchingWorkflow:
    def __init__(self, service, user_id, resume_text, position, resume_id=""):
        self.resume_id = resume_id
        self.position_key = position.key
        self.cache_id = None
        self.service, self.session = service, service._session
        self.user_id, self.resume_text, self.position = user_id, resume_text, position
        self.ai_settings = AiSettings(self.session)
        self.cache = AiMatchCacheRepository(self.session)
        self.messages = []
        self.active = None
        graph = StateGraph(MatchState)
        for name in ("gate", "context", "score", "validate", "repair", "save"):
            graph.add_node(name, self._timed(name, getattr(self, "_" + name)))
        graph.add_edge(START, "gate")
        graph.add_conditional_edges("gate", lambda s: END if s.get("result") else "context")
        graph.add_conditional_edges("context", lambda s: END if s.get("result") else "score")
        graph.add_conditional_edges("score", lambda s: END if s.get("result") else "validate")
        graph.add_conditional_edges("validate", self._after_validation)
        graph.add_conditional_edges("repair", lambda s: END if s.get("result") else "validate")
        graph.add_edge("save", END)
        # No checkpointer: resume/JD/model responses must not be checkpointed to disk.
        self.graph = graph.compile()

    @staticmethod
    def _fallback(kind, message):
        return {
            "failure": kind,
            "result": {
                "status": "fallback",
                "ai_score": None,
                "reason": "",
                "degrade_message": message,
            },
        }

    def _timed(self, name, node):
        async def execute(state):
            started = time.monotonic()
            try:
                update = await node(state)
            except Exception as exc:
                self.session.rollback()
                from app.ai.matching.service import logger

                logger.error("matching_node_failed", node=name, error_type=type(exc).__name__)
                update = self._fallback("internal_error", "该职位匹配执行异常，已使用规则评分")
                if name in ("score", "repair"):
                    update["llm_calls"] = state.get("llm_calls", 0) + 1
                if name == "repair":
                    update["repairs"] = 1
            stage = {
                "node": name,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "status": "fallback"
                if update.get("result", {}).get("status") == "fallback"
                else ("invalid" if name == "validate" and not update.get("parsed") else "ok"),
            }
            return {**update, "stages": state.get("stages", []) + [stage]}

        return execute

    async def _gate(self, state):
        degraded = self.service._degrade_or_none()
        return self._fallback(*degraded) if degraded else {}

    async def _context(self, state):
        self.active = ModelConfigRepository(self.session).get_active()
        if self.active is None:
            return self._fallback("no_active_config", "未配置模型服务，使用规则评分")
        self.model_hash = model_hash(self.session, self.active)
        resume, insufficient = prepare_resume_for_send(self.resume_text, self.ai_settings)
        if insufficient:
            return self._fallback("input_insufficient", "简历可用内容过少，已使用规则评分")
        self.r_hash = resume_hash_of(self.resume_text, self.resume_id)
        jd_text, fallback = await fetch_jd(self.session, self.position, self.ai_settings)
        if fallback:
            return self._fallback("jd_unavailable", "缺少可核对的职位详情，请补充 JD 后再精排")
        self.j_hash = job_hash(self.position, self.model_hash, jd_text)
        cached = self.cache.find(self.user_id, self.r_hash, self.position_key, self.j_hash)
        if cached is not None:
            from app.infra.metrics import inc_ai_cache_hit

            inc_ai_cache_hit("match")
            self.cache_id = cached.revision
            return {
                "cache_hit": True,
                "result": {
                    "status": "ok",
                    "ai_score": cached.score,
                    "reason": cached.reason,
                    "degrade_message": "",
                },
            }
        jd = prepare_jd_for_send(jd_text, self.ai_settings)
        self.sent_jd, self.sent_resume = jd, resume
        self.messages = build_match_messages(jd, resume)
        return {}

    async def _call(self, state, messages):
        from app.ai.matching import service as matching

        # 生成和重试时再次检查配置，禁止把原先准备好的正文发送到新端点。
        active = ModelConfigRepository(self.session).get_active()
        if active is None or model_hash(self.session, active) != self.model_hash:
            return self._fallback("config_changed", "模型或隐私设置已变更，请重新发起匹配")
        started = time.monotonic()
        calls = state.get("llm_calls", 0) + 1
        try:
            content = await matching.get_llm_client().chat(
                base_url=self.active.base_url,
                model_name=self.active.model_name,
                api_key=ModelConfigService._decrypt_key(self.active) or None,
                messages=messages,
                call_kind=CallKind.match,
                provider=self.active.provider,
            )
        except LlmCallError as exc:
            self.service._record_call(
                self.active.provider,
                CallKind.match,
                exc,
                int((time.monotonic() - started) * 1000),
            )
            config = ModelConfigService(self.session)
            if exc.kind in (FailureKind.invalid_key, FailureKind.insufficient_quota):
                config.mark_hard_degrade(exc.kind)
            else:
                config.mark_transient_degrade(exc.kind.value)
            return {**self._fallback(exc.kind.value, exc.message), "llm_calls": calls}
        parsed = matching.parse_score_response(content)
        error = None if parsed else LlmCallError(FailureKind.bad_format, "模型评分格式异常")
        self.service._record_call(
            self.active.provider,
            CallKind.match,
            error,
            int((time.monotonic() - started) * 1000),
        )
        return {"raw": content, "llm_calls": calls}

    async def _score(self, state):
        return await self._call(state, self.messages)

    def _verified_reason(self, reason: str) -> str | None:
        """只展示能在各自出站文本中找到的引文，禁止拼接模型自由生成的经历。"""
        matched = re.findall(r"「([^」]+)」", reason)
        gaps = re.findall(r"『([^』]+)』", reason)
        if any(part not in self.sent_resume for part in matched):
            return None
        if any(part not in self.sent_jd for part in gaps):
            return None
        excerpts = [f"简历「{part}」" for part in matched] + [f"待确认『{part}』" for part in gaps]
        if not excerpts:
            # 兼容旧模型仅返回技能词的情况，未提供依据时不能将推测呈现为事实。
            text = (
                reason
                if reason in self.sent_resume
                else "模型未提供可核对的引文，请查看岗位要求与简历原文"
            )
        else:
            text = "，".join(excerpts)
        return EMAIL_PATTERN.sub("[邮箱已隐藏]", PHONE_PATTERN.sub("[手机号已隐藏]", text))

    async def _validate(self, state):
        from app.ai.matching.service import parse_score_response

        parsed = parse_score_response(state["raw"])
        if parsed:
            score, reason = parsed
            verified = self._verified_reason(reason)
            if verified is None:
                return self._fallback("unsupported_evidence", "模型引文与原文不符，已使用规则评分")
            return {"parsed": (score, verified), "failure": ""}
        if state.get("repairs", 0) >= 1:
            return {
                **self._fallback("bad_format", "模型返回格式异常，已使用规则评分"),
                "parsed": None,
            }
        return {"parsed": None, "failure": "bad_format"}

    @staticmethod
    def _after_validation(state):
        if state.get("result"):
            return END
        return "save" if state.get("parsed") else "repair"

    async def _repair(self, state):
        # Re-evaluate from the same masked context; never echo arbitrary model output into a new prompt.
        messages = self.messages + [
            {
                "role": "user",
                "content": "上次返回未通过格式校验。请重新依据以上材料评估，只输出一个JSON对象："
                "score为0到100的整数，reason为非空字符串；不得重复字段或编造经历。",
            }
        ]
        return {**await self._call(state, messages), "repairs": 1}

    async def _save(self, state):
        score, reason = state["parsed"]
        row = self.cache.save(
            self.user_id,
            self.r_hash,
            self.position_key,
            self.j_hash,
            score,
            reason,
        )
        self.session.commit()
        self.cache_id = row.revision
        return {
            "result": {
                "status": "ok",
                "ai_score": score,
                "reason": reason,
                "degrade_message": "",
            }
        }

    async def run(self):
        started = time.monotonic()
        state = await self.graph.ainvoke(
            {"repairs": 0, "llm_calls": 0, "stages": [], "cache_hit": False},
            config={"recursion_limit": 16},
        )
        run_id = str(uuid.uuid4())
        row = AiMatchRunRow(
            run_id=run_id,
            user_id=self.user_id,
            position_id=self.position_key,
            status=state["result"]["status"],
            failure_kind=state.get("failure", ""),
            cache_hit=state.get("cache_hit", False),
            duration_ms=int((time.monotonic() - started) * 1000),
            llm_calls=state.get("llm_calls", 0),
            repair_count=state.get("repairs", 0),
            stages_json=json.dumps(state["stages"], ensure_ascii=False),
        )
        try:
            self.session.add(row)
            self.session.flush()
            stale = list(
                self.session.scalars(
                    select(AiMatchRunRow.run_id)
                    .where(AiMatchRunRow.user_id == self.user_id)
                    .order_by(AiMatchRunRow.created_at.desc(), AiMatchRunRow.run_id.desc())
                    .offset(settings.ai_call_log_capacity)
                )
            )
            if stale:
                self.session.execute(delete(AiMatchRunRow).where(AiMatchRunRow.run_id.in_(stale)))
            self.session.commit()
        except Exception:
            self.session.rollback()
            from app.ai.matching.service import logger

            logger.error("matching_trace_write_failed")
            run_id = None
        return {**state["result"], "run_id": run_id, "cache_id": self.cache_id}
