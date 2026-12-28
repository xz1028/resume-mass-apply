"""增量轮询和条件圈选共用有效评分。读取绝不请求平台或模型。"""

from sqlalchemy.orm import Session

from app.ai.cache import job_hash, model_hash, resume_hash_of
from app.ai.config.service import ModelConfigService
from app.ai.inputs import load_resume
from app.ai.models import AiMatchResultRow
from app.ai.repositories import AiMatchCacheRepository, ModelConfigRepository
from app.domain.models import JobPosition
from app.infra.logging import get_logger

logger = get_logger("effective_score")


def current_scores(
    session: Session,
    user_id: str,
    positions: list[JobPosition],
    resume_id: str | None = None,
) -> dict[str, AiMatchResultRow]:
    if not positions or ModelConfigService(session).availability()["state"] != "ready":
        return {}
    active = ModelConfigRepository(session).get_active()
    if active is None:
        return {}
    resume = load_resume(session, user_id, resume_id)
    if resume.error:
        return {}
    model = model_hash(session, active)
    jobs = {p.key: job_hash(p, model) for p in positions}
    return AiMatchCacheRepository(session).current(
        user_id, resume_hash_of(resume.text, resume.resume_id), jobs
    )


def overlay_effective_scores(
    session: Session, user_id: str, items: list[dict], resume_id: str | None = None
) -> list[dict]:
    """每次先清空旧叠加，避免规则缓存中残留过期或已禁用的 AI 分。"""
    for item in items:
        item["effective_score"] = item.get("match_score") or 0
    try:
        positions = [item["position"] for item in items if item.get("position") is not None]
        scores = current_scores(session, user_id, positions, resume_id)
        for item in items:
            position = item.get("position")
            cached = scores.get(position.key) if position else None
            if cached is not None:
                item["effective_score"] = cached.score
    except Exception as exc:
        logger.warning("effective_score_overlay_failed", error_type=type(exc).__name__)
    return items
