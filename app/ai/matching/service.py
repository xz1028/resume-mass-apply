"""AI 匹配服务：降级判定链、评分解析校验、双指纹缓存、逐职位处理链。

D1 红线：AI 不进推荐主链路（GET /recommendations 的 match_score 语义零改动）；
降级判定链逐级短路：AI 开关关→无激活配置→配置级冷却中→缓存命中→输入不足；
单职位失败仅标记 fallback 不中断批任务。
"""

import asyncio
import hashlib
import json
import re

from sqlalchemy.orm import Session

from app.ai.ai_settings import AiSettings
from app.ai.config.service import ModelConfigService
from app.ai.llm.client import LlmCallError
from app.ai.llm.client import get_llm_client  # noqa: F401 - shared client injection point for the workflow
from app.ai.models import CallKind
from app.ai.repositories import AiCallLogRepository
from app.config import settings
from app.domain.models import JobPosition
from app.infra.logging import get_logger

logger = get_logger("ai_matching")

REASON_MAX_CHARS = 500


def resume_hash_of(resume_text: str) -> str:
    """简历指纹：sha256(默认简历解密全文)，与既有 matching_service 缓存键同源同算法。"""
    return hashlib.sha256(resume_text.encode("utf-8")).hexdigest()


def jd_hash_of(jd_text: str) -> str:
    """JD 指纹：sha256(实际使用 JD 文本)——发送什么就缓存什么。"""
    return hashlib.sha256(jd_text.encode("utf-8")).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def parse_score_response(content: str) -> tuple[int, str] | None:
    """容错提取 JSON 评分对象：score 0-100 整数 + reason ≤500 字；异常返回 None（bad_format）。"""
    if not isinstance(content, str) or not content.strip():
        return None
    stripped = content.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", stripped).strip()
    try:
        data = json.loads(stripped, object_pairs_hook=_unique_object)
    except (ValueError, TypeError):
        # Only unwrap surrounding prose. Never fish nested fields out of valid,
        # but schema-invalid, top-level JSON (including arrays).
        start = stripped.find("{")
        if start < 0:
            return None
        try:
            data, _ = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(
                stripped[start:]
            )
        except (ValueError, TypeError):
            return None
    if not isinstance(data, dict):
        return None
    score, reason = data.get("score"), data.get("reason")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    if not (0 <= score <= 100) or score != int(score):
        return None
    if not isinstance(reason, str) or not reason.strip():
        return None
    return int(score), reason.strip()[:REASON_MAX_CHARS]


class AiMatchingService:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ---------- 降级判定链 ----------

    def _degrade_or_none(self) -> tuple[str, str] | None:
        """逐级短路：返回 (降级原因, 用户提示) 或 None（可继续）。"""
        ai_settings = AiSettings(self._session)
        if not ai_settings.enabled:
            return "ai_disabled", "AI 功能未启用，使用规则评分"
        availability = ModelConfigService(self._session).availability()
        state = availability["state"]
        if state == "off":
            return "no_active_config", "未配置模型服务，使用规则评分"
        if state == "degraded_cooldown":
            return "config_cooldown", availability["message"]
        return None

    # ---------- 单职位处理 ----------

    async def score_one(
        self,
        user_id: str,
        resume_text: str,
        position: JobPosition,
    ) -> dict:
        """单职位评分链：缓存命中→JD 获取→脱敏截断→Prompt→LLM→解析校验→落缓存。

        返回 {status: ok|fallback, ai_score, reason, degrade_message}。
        """
        from app.ai.matching.workflow import MatchingWorkflow

        return await MatchingWorkflow(self, user_id, resume_text, position).run()

    # ---------- 批处理（编排器调用） ----------

    async def score_batch(
        self,
        user_id: str,
        resume_text: str,
        positions: list[JobPosition],
        on_progress=None,
    ) -> dict:
        """逐职位串行处理（Semaphore 并发由编排器控制；此处逐职位独立提交）。"""
        results: dict[str, dict] = {}
        semaphore = asyncio.Semaphore(settings.ai_concurrency)

        async def _one(position: JobPosition) -> None:
            async with semaphore:
                result = await self.score_one(user_id, resume_text, position)
                results[position.position_id] = result
                if on_progress is not None:
                    on_progress(position.position_id, result)

        await asyncio.gather(*[_one(p) for p in positions], return_exceptions=False)
        return results

    def _record_call(
        self,
        provider: str,
        call_kind: CallKind,
        exc: LlmCallError | None,
        duration_ms: int = 0,
    ) -> None:
        from app.infra.metrics import inc_ai_call

        try:
            AiCallLogRepository(self._session).append(
                provider=provider,
                call_type=call_kind.value,
                result="success" if exc is None else "failed_degraded",
                failure_kind=exc.kind.value if exc is not None else "",
                duration_ms=duration_ms,
                attempted=1,
            )
            self._session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("ai_call_log_failed")
            self._session.rollback()
        inc_ai_call(
            provider=provider,
            call_type=call_kind.value,
            result="success" if exc is None else "failed_degraded",
        )
