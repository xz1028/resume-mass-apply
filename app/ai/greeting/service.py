"""招呼语仅适用于沟通平台。编辑版优先，模型结果失效时使用安全模板。"""

import re
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.ai.ai_settings import AiSettings
from app.ai.cache import job_hash, model_hash, resume_hash_of
from app.ai.config.service import ModelConfigService
from app.ai.inputs import load_resume
from app.ai.jd.fetcher import fetch_jd
from app.ai.llm.client import LlmCallError, get_llm_client
from app.ai.models import CallKind, FailureKind, GreetingSource
from app.ai.privacy import (
    EMAIL_PATTERN,
    PHONE_PATTERN,
    prepare_jd_for_send,
    prepare_resume_for_send,
)
from app.ai.prompts import build_greeting_messages
from app.ai.repositories import AiGreetingRepository, ModelConfigRepository
from app.api.v1.errors import (
    GreetingEditConflictError,
    GreetingTooLongError,
    InvalidParamError,
    NotFoundError,
)
from app.config import settings
from app.domain.models import JobPosition, TaskStatus
from app.infra.logging import get_logger
from app.repositories.repos import PositionRepository, TaskRepository

logger = get_logger("greeting_service")

GREETING_PLATFORMS = {"boss_zhipin", "mock_platform"}
DEFAULT_TEMPLATE = "您好，我对贵公司「{title}」职位很感兴趣，期待进一步沟通，感谢您的时间！"

# 沟通平台不会发送简历附件。模型文本、人工编辑和旧库文本均需检查。
_ATTACHMENT = re.compile(
    r"附[上件带送]|随附|已附|(?:简历|cv|resume).{0,10}(已发|已投|已提|已传|随|附|查收|查阅|发给|发送|投递)"
    r"|(?:已|随).{0,8}(?:发|上传|提交|投|附|寄).{0,6}(?:简历|cv|resume)"
    r"|(?:查收|查阅|请见).{0,5}简历|attach(?:ed|ment)|enclosed",
    re.I,
)


def sanitize_greeting(text: str, max_len: int) -> str:
    cleaned = PHONE_PATTERN.sub("", text)
    cleaned = EMAIL_PATTERN.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    if _ATTACHMENT.search(re.sub(r"\s", "", cleaned)):
        return ""
    return cleaned[:max_len]


def template_greeting(position: JobPosition) -> str:
    title = sanitize_greeting(position.title, 80) or "招聘"
    return DEFAULT_TEMPLATE.format(title=title)


class GreetingService:
    def __init__(self, session: Session) -> None:
        self._session = session

    async def generate_one(
        self,
        user_id: str,
        resume_text: str,
        position: JobPosition,
        delivery_task_id: str,
        *,
        resume_id: str = "",
    ) -> dict:
        repo = AiGreetingRepository(self._session)
        options = AiSettings(self._session)
        fallback = {
            "status": "template",
            "text": template_greeting(position),
            "source": GreetingSource.template.value,
        }
        if ModelConfigService(self._session).availability()["state"] != "ready":
            return fallback
        active = ModelConfigRepository(self._session).get_active()
        if active is None:
            return fallback
        config = model_hash(self._session, active, greeting=True)
        masked_resume, insufficient = prepare_resume_for_send(resume_text, options)
        if insufficient:
            return fallback

        jd, _ = await fetch_jd(self._session, position, options)
        active = ModelConfigRepository(self._session).get_active()
        if active is None or model_hash(self._session, active, greeting=True) != config:
            return fallback
        r_hash = resume_hash_of(resume_text, resume_id)
        j_hash = job_hash(position, config, jd)
        cached = repo.find(user_id, r_hash, position.key, j_hash)
        if cached is not None:
            from app.infra.metrics import inc_ai_cache_hit

            inc_ai_cache_hit("greeting")
            content = cached.text  # 编辑只属于当前清单，不能从其他清单继承。
        else:
            messages = build_greeting_messages(
                prepare_jd_for_send(jd, options),
                masked_resume,
                options.greeting_tone,
                options.greeting_max_len,
            )
            try:
                content = await get_llm_client().chat(
                    base_url=active.base_url,
                    model_name=active.model_name,
                    api_key=ModelConfigService._decrypt_key(active) or None,
                    messages=messages,
                    call_kind=CallKind.greeting,
                    provider=active.provider,
                )
            except LlmCallError as exc:
                if exc.kind in (FailureKind.invalid_key, FailureKind.insufficient_quota):
                    ModelConfigService(self._session).mark_hard_degrade(exc.kind)
                logger.warning("greeting_llm_failed", position_id=position.key, kind=exc.kind.value)
                return fallback

        text = sanitize_greeting(content, options.greeting_max_len) if isinstance(content, str) else ""
        if not text:
            return fallback
        # 等待模型期间可能已经确认。禁止迟到的回复替换用户确认时的消息。
        task = TaskRepository(self._session).get(delivery_task_id)
        if task is None or task.status != TaskStatus.pending_confirm:
            return fallback
        if cached is None or cached.delivery_task_id != delivery_task_id:
            repo.save(
                user_id=user_id,
                resume_hash=r_hash,
                position_id=position.key,
                jd_hash=j_hash,
                delivery_task_id=delivery_task_id,
                text=text,
                source=GreetingSource.ai.value,
                generated_at=cached.generated_at if cached is not None else None,
            )
            self._session.commit()
        return {"status": "ok", "text": text, "source": GreetingSource.ai.value}

    def list_for_task(self, delivery_task_id: str, position_id: str | None = None) -> list[dict]:
        """预览与实际发送共用同一套检查，旧版本、过期或不安全的结果不复用。"""
        task = TaskRepository(self._session).get(delivery_task_id)
        if task is None:
            raise NotFoundError("投递任务不存在")
        ids = task.target_position_ids
        if position_id is not None:
            ids = [position_id] if position_id in ids else []
        positions = PositionRepository(self._session).get_by_ids(ids)
        repo = AiGreetingRepository(self._session)
        rows = {row.position_id: row for row in repo.find_by_task(delivery_task_id)}
        r_hash = model = None
        if rows and ModelConfigService(self._session).availability()["state"] == "ready":
            active = ModelConfigRepository(self._session).get_active()
            resume = load_resume(self._session, task.user_id, task.resume_id)
            if active and not resume.error:
                r_hash = resume_hash_of(resume.text, resume.resume_id)
                model = model_hash(self._session, active, greeting=True)
        limit = AiSettings(self._session).greeting_max_len
        cutoff = datetime.now() - timedelta(seconds=settings.ai_greeting_cache_ttl_seconds)
        items = []
        for position in positions:
            if position.platform_id not in GREETING_PLATFORMS:
                continue
            row = rows.get(position.key)
            source, text = GreetingSource.template, ""
            if row and row.user_id == task.user_id:
                if row.edited_text:
                    source, text = GreetingSource.edited, sanitize_greeting(row.edited_text, limit)
                elif (
                    model
                    and row.resume_hash == r_hash
                    and row.generated_at > cutoff
                    and row.jd_hash == job_hash(position, model)
                ):
                    source, text = GreetingSource.ai, sanitize_greeting(row.text, limit)
            if not text:
                source, text = GreetingSource.template, template_greeting(position)
            items.append(
                {"position_id": position.key, "text": text, "source": source.value, "generating": False}
            )
        return items

    def edit(self, delivery_task_id: str, position_id: str, text: str) -> dict:
        task = TaskRepository(self._session).get(delivery_task_id)
        if task is None or task.status != TaskStatus.pending_confirm:
            raise GreetingEditConflictError("任务已确认或已终态，招呼语不可再编辑")
        position = PositionRepository(self._session).get(position_id)
        if (
            position_id not in task.target_position_ids
            or position is None
            or position.platform_id not in GREETING_PLATFORMS
        ):
            raise InvalidParamError("该职位不属于当前招呼语清单")
        limit = AiSettings(self._session).greeting_max_len
        text = (text or "").strip()
        if len(text) > limit:
            raise GreetingTooLongError(f"招呼语超过长度上限（{limit} 字）")
        cleaned = sanitize_greeting(text, limit)
        if not cleaned:
            raise InvalidParamError("请输入有效招呼语，本次沟通不发送简历附件")
        repo = AiGreetingRepository(self._session)
        if not repo.set_edited(delivery_task_id, position_id, cleaned):
            row = repo.save(
                user_id=task.user_id,
                resume_hash="",
                position_id=position_id,
                jd_hash="",
                delivery_task_id=delivery_task_id,
                text="",
                source=GreetingSource.template.value,
            )
            row.edited_text = cleaned
        self._session.commit()
        return {"position_id": position_id, "text": cleaned, "source": GreetingSource.edited.value}

    def final_greeting(self, delivery_task_id: str, position_id: str) -> str | None:
        try:
            items = self.list_for_task(delivery_task_id, position_id)
            return items[0]["text"] if items else None
        except Exception as exc:
            logger.warning(
                "final_greeting_read_failed", position_id=position_id, error_type=type(exc).__name__
            )
            return None
