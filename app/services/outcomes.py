"""Cohorts by creation time. One application contributes its current outcome only."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.domain.identity import position_key
from app.repositories.orm import DeliveryRecordRow, PreviewRow


def describe(counts):
    total = sum(counts.values())
    sent = sum(
        counts[s]
        for s in (
            "delivered",
            "messaged",
            "viewed",
            "replied",
            "interview_invited",
            "offer",
            "no_reply",
            "rejected",
        )
    )
    interviews = counts["interview_invited"] + counts["offer"]
    replies = counts["replied"] + counts["rejected"] + interviews
    unknown = counts["unverified"] + counts["contacted"] + counts["pending"]
    return dict(
        total=total,
        sent=sent,
        interviews=interviews,
        replies=replies,
        offers=counts["offer"],
        unknown=unknown,
        no_reply=counts["no_reply"],
        rejected=counts["rejected"],
        reply_rate=round(replies / sent, 4) if sent else None,
        interview_rate=round(interviews / sent, 4) if sent else None,
    )


def summary(session, user_id, days):
    now = datetime.now()
    rows = select(DeliveryRecordRow).where(
        DeliveryRecordRow.user_id == user_id,
        DeliveryRecordRow.created_at >= now - timedelta(days=days),
        DeliveryRecordRow.created_at <= now,
    )
    previews = {
        (p.task_id, p.job_key): p.metrics
        for p in session.scalars(
            select(PreviewRow).where(
                PreviewRow.task_id.in_(
                    rows.with_only_columns(DeliveryRecordRow.task_id)
                )
            )
        )
    }
    groups = {
        k: defaultdict(Counter)
        for k in ("resume", "platform", "direction", "score", "greeting")
    }
    gaps = Counter()
    counts = Counter()
    for row in session.scalars(rows):
        status = row.status
        counts[status] += 1
        info = previews.get(
            (row.task_id, position_key(row.platform_id, row.position_id)), {}
        )
        gaps.update(info.get("gaps", []))
        score = info.get("score")
        band = (
            "未知"
            if score is None
            else "信息不足"
            if info.get("insufficient")
            else "80–100"
            if score >= 80
            else "60–79"
            if score >= 60
            else "0–59"
        )
        cv = row.resume_snapshot
        labels = dict(
            resume=f"{cv['name']} · {cv['content_hash'][:8]}",
            platform=row.platform_id,
            direction=info.get("direction", "未知"),
            score=band,
            greeting=info.get("greeting", "未知"),
        )
        for key, value in labels.items():
            groups[key][value][status] += 1
    return dict(
        days=days,
        summary=describe(counts),
        groups={
            key: sorted(
                [
                    dict(label=label, **describe(values))
                    for label, values in group.items()
                ],
                key=lambda r: (-r["total"], r["label"]),
            )
            for key, group in groups.items()
        },
        gaps=gaps.most_common(10),
    )
