"""投递记录与统计 REST API（design 2.2.2 接口组 6）。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from app.domain.models import DeliveryStatus
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_id, get_session
from app.repositories.repos import PositionRepository, RecordRepository
from app.domain.identity import position_key

router = APIRouter(prefix="/api/v1", tags=["delivery-records"])


class ResumeSnapshotDTO(BaseModel):
    name: str
    format: str
    content_hash: str
    created_at: datetime


class DeliveryRecordDTO(BaseModel):
    record_id: str
    task_id: str
    position_id: str
    platform_id: str
    position_title: str
    company: str
    status: str
    delivered_at: datetime | None
    status_updated_at: datetime
    failure_reason: str | None
    resume_snapshot: ResumeSnapshotDTO


class RecordPageDTO(BaseModel):
    items: list[DeliveryRecordDTO]
    total: int
    page: int
    page_size: int


class StatisticsDTO(BaseModel):
    total: int
    status_distribution: dict[str, int]
    platform_distribution: dict[str, int]
    recent_7_days: list[dict]


@router.get("/delivery-records", response_model=RecordPageDTO)
def list_delivery_records(
    status: str | None = None,
    platform: str | None = None,
    since: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
    user_id: str = Depends(get_current_user_id),
    session: Session = Depends(get_session),
) -> RecordPageDTO:
    records, total = RecordRepository(session).list_by_user(
        user_id,
        status=status,
        platform_id=platform,
        since=since,
        page=page,
        page_size=page_size,
    )
    positions = {
        p.key: p
        for p in PositionRepository(session).get_by_ids(
            [position_key(r.platform_id, r.position_id) for r in records]
        )
    }
    items = []
    for r in records:
        position = positions.get(position_key(r.platform_id, r.position_id))
        items.append(
            DeliveryRecordDTO(
                record_id=r.record_id,
                task_id=r.task_id,
                position_id=r.position_id,
                platform_id=r.platform_id,
                position_title=position.title if position else "",
                company=position.company if position else "",
                status=r.status.value,
                delivered_at=r.delivered_at,
                status_updated_at=r.status_updated_at,
                failure_reason=r.failure_reason,
                resume_snapshot=ResumeSnapshotDTO(
                    name=r.resume_snapshot.name,
                    format=r.resume_snapshot.format,
                    content_hash=r.resume_snapshot.content_hash,
                    created_at=r.resume_snapshot.created_at,
                ),
            )
        )
    return RecordPageDTO(items=items, total=total, page=page, page_size=page_size)


@router.get("/delivery-statistics", response_model=StatisticsDTO)
def get_delivery_statistics(
    user_id: str = Depends(get_current_user_id),
    session: Session = Depends(get_session),
) -> dict:
    return RecordRepository(session).statistics(user_id)


@router.get("/outcomes")
def outcomes(
    days: int = Query(30, ge=1, le=365),
    user_id: str = Depends(get_current_user_id),
    session: Session = Depends(get_session),
):
    from app.services.outcomes import summary

    return summary(session, user_id, days)


class Feedback(BaseModel):
    status: DeliveryStatus


@router.put("/delivery-records/{record_id}/feedback")
def feedback(
    record_id: str,
    req: Feedback,
    user_id: str = Depends(get_current_user_id),
    session: Session = Depends(get_session),
):
    from sqlalchemy import update
    from app.repositories.orm import DeliveryRecordRow, DeliveryTaskRow
    from app.infra.audit import record_audit, AuditAction
    from app.api.v1.errors import TaskStateConflictError, NotFoundError

    row = session.get(DeliveryRecordRow, record_id)
    if not row or row.user_id != user_id:
        raise NotFoundError("找不到这条投递记录")
    task = session.get(DeliveryTaskRow, row.task_id)
    if req.status.value == "pending" or (task and task.status == "executing"):
        raise TaskStateConflictError("执行中不能更正，不能恢复到待投递")
    old = row.status
    now = datetime.now()
    delivered = row.delivered_at
    if req.status.value in {"failed", "unverified", "contacted", "messaged"}:
        delivered = None
    elif req.status.value == "delivered" and not delivered:
        delivered = row.created_at
    result = session.execute(
        update(DeliveryRecordRow)
        .where(
            DeliveryRecordRow.record_id == record_id, DeliveryRecordRow.status == old
        )
        .values(
            status=req.status.value,
            status_updated_at=now,
            delivered_at=delivered,
            failure_reason=None,
            idempotency_key="manual",
        )
    )
    if result.rowcount != 1:
        raise TaskStateConflictError("状态已变化，请刷新")
    record_audit(
        session, AuditAction.FEEDBACK, f"{record_id} {old} -> {req.status.value}"
    )
    session.commit()
    return {"record_id": record_id, "status": req.status.value}
