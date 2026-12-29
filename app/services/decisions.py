"""Local, version-aware decision support. Never schedules delivery or calls a model API."""

import re
from collections import defaultdict
from datetime import datetime

from sqlalchemy import select

from app.ai.inputs import load_resume
from app.api.v1.errors import NotFoundError
from app.domain.identity import position_key
from app.matching.ranking import rank_many
from app.parsers.resume_parser import DefaultResumeParser, ResumeRawText
from app.repositories.orm import DeliveryRecordRow
from app.repositories.repos import ResumeRepository, SeekerRepository, SettingRepository


def profile_of(text):
    return DefaultResumeParser().build_profile(ResumeRawText(text, True))


def snapshot_metrics(session, user_id, jobs, raw):
    if not raw.parseable:
        return [{} for _ in jobs]
    intent = SeekerRepository(session).get_or_create(user_id).intention
    results = rank_many(DefaultResumeParser().build_profile(raw), jobs, intent)
    return [
        dict(
            score=item["score"],
            gaps=item["gaps"],
            insufficient=item["insufficient"],
            direction=direction(job),
        )
        for item, job in zip(results, jobs, strict=True)
    ]


def direction(job):
    for name, pattern in [
        ("自动化", r"自动化|PLC|组态|工控|机器人|运动控制"),
        ("电气", r"电气|电力|配电|电机|电网|能源"),
        ("AI / 数据", r"\bAI|智能体|算法|数据|机器学习|大模型|人工智能|深度学习"),
        ("软件开发", r"开发|后端|软件|前端|程序员|架构"),
    ]:
        if re.search(pattern, job.title, re.I):
            return name
    return job.industry or "其他"


def order(row):
    return (bool(row["constraints"]), -row["score"], -row["coverage"])


def group_id(job):
    return tuple(
        re.sub(r"\s+", "", x).casefold() for x in (job.company, job.title, job.city)
    )


def decisions(
    service,
    user_id,
    *,
    query="",
    resume_id=None,
    strict=False,
    saved_only=False,
    hide_agencies=False,
    page=1,
    page_size=20,
):
    s = service._session
    resumes = ResumeRepository(s).list_by_user(user_id)
    if resume_id and not any(r.resume_id == resume_id for r in resumes):
        raise NotFoundError("所选简历不存在")
    intent = SeekerRepository(s).get_or_create(user_id).intention
    now = datetime.now()
    query = query.casefold().strip()
    saved = set(SettingRepository(s).get(f"saved:{user_id}", [])) if saved_only else None
    jobs = [
        p
        for p in service._candidate_positions(user_id)
        if (saved is None or p.key in saved)
        and p.publish_expire_at > now
        and query in " ".join([p.title, p.company, p.city, p.jd_text or ""]).casefold()
        and not (
            hide_agencies
            and (p.signals.get("is_headhunter") or p.signals.get("is_outsourcing"))
        )
    ]
    versions = []
    ranked = defaultdict(list)
    for resume in sorted(resumes, key=lambda r: not r.is_default):
        meta = dict(
            resume_id=resume.resume_id, name=resume.name, default=resume.is_default
        )
        source = load_resume(s, user_id, resume.resume_id)
        versions.append({**meta, "error": source.error})
        if source.error or (resume_id and resume_id != resume.resume_id):
            continue
        values = rank_many(profile_of(source.text), jobs, intent)
        for p, value in zip(jobs, values, strict=True):
            ranked[p.key].append({**meta, **value})
    history = {}
    for platform, identifier, status in s.execute(
        select(
            DeliveryRecordRow.platform_id,
            DeliveryRecordRow.position_id,
            DeliveryRecordRow.status,
        )
        .where(DeliveryRecordRow.user_id == user_id)
        .order_by(DeliveryRecordRow.created_at.desc())
    ):
        history.setdefault(position_key(platform, identifier), status)
    grouped = defaultdict(list)
    for p in jobs:
        options = sorted(ranked[p.key], key=order)
        if not options or (strict and options[0]["constraints"]):
            continue
        grouped[group_id(p)].append(
            dict(
                **options[0],
                position_id=p.key,
                platform=p.platform_id,
                company=p.company,
                city=p.city,
                title=p.title,
                direction=direction(p),
                salary_min=p.salary_min,
                salary_max=p.salary_max,
                signals=p.signals,
                experience=p.experience_req,
                fetched_at=p.fetched_at,
                history=history.get(p.key),
                versions=options,
                has_jd=bool(p.jd_text),
                demo_only=p.position_id.startswith("demo_x_"),
            )
        )
    rows = []
    for matches in grouped.values():
        # Keep alternate sources visible and selectable, never auto-submit a group.
        matches.sort(key=lambda r: (bool(r["history"]), *order(r)))
        rows.append({**matches[0], "sources": matches})
    rows.sort(key=order)
    start = (page - 1) * page_size
    return dict(
        total=len(rows),
        source_count=sum(map(len, grouped.values())),
        resumes=versions,
        items=rows[start : start + page_size],
        page=page,
        page_size=page_size,
    )
