from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_id, get_matching_service, get_session
from app.api.v1.errors import NotFoundError, InvalidParamError
from app.repositories.repos import PositionRepository, ResumeRepository
from app.services.decisions import decisions
from app.services.matching_service import MatchingService

router = APIRouter(prefix="/api/v1/decisions", tags=["decisions"])


@router.get("")
def board(
    query: str = "",
    resume_id: str | None = None,
    saved_only: bool = False,
    strict: bool = False,
    hide_agencies: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    user_id: str = Depends(get_current_user_id),
    svc: MatchingService = Depends(get_matching_service),
):
    return decisions(
        svc,
        user_id,
        query=query,
        resume_id=resume_id,
        saved_only=saved_only,
        strict=strict,
        hide_agencies=hide_agencies,
        page=page,
        page_size=page_size,
    )


class ManualJD(BaseModel):
    position_id: str
    jd: str = Field(min_length=1, max_length=30000)


@router.put("/jd")
def store_description(req: ManualJD, session: Session = Depends(get_session)):
    repo = PositionRepository(session)
    p = repo.get(req.position_id)
    if not p:
        raise NotFoundError("岗位不存在")
    if not req.jd.strip():
        raise InvalidParamError("职位描述不能为空")
    p.jd_text = req.jd.strip()
    p.jd_fetched_at = datetime.now()
    p.signals = {**p.signals, "jd_source": "manual"}
    repo.upsert(p)
    session.commit()
    return {"position_id": p.key, "saved": True}


class Pair(BaseModel):
    position_id: str
    resume_id: str


class Rerank(BaseModel):
    pairs: list[Pair] = Field(min_length=1, max_length=10)


@router.post("/rerank")
async def refine(
    req: Rerank,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    from app.ai.tasks import rerank

    pairs = []
    for item in req.pairs:
        job = PositionRepository(session).get(item.position_id)
        if not job or not ResumeRepository(session).get(user_id, item.resume_id):
            raise NotFoundError("岗位或简历已变更，请刷新")
        if job.expired or job.publish_expire_at <= datetime.now():
            raise InvalidParamError("岗位已过期")
        pairs.append((job, item.resume_id))
    results = await rerank(session, user_id, pairs)
    return {
        "items": [
            {**pair.model_dump(), **result}
            for pair, result in zip(req.pairs, results, strict=True)
        ]
    }
