"""Read-only, parameterized SQL reports. Operational success is not matching accuracy."""

import json
from collections import defaultdict
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.repositories.repos import PositionRepository


def matching_analytics(session: Session, user_id: str, since: datetime, until: datetime) -> dict:
    # sqlite3 legacy mode does not BEGIN on SELECT. Pin the report's queries to
    # one WAL snapshot even while another connection writes or evicts runs.
    connection = session.connection()
    if (
        connection.dialect.name == "sqlite"
        and not connection.connection.driver_connection.in_transaction
    ):
        connection.exec_driver_sql("BEGIN")
    params = {
        "user_id": user_id,
        "since": since.strftime("%Y-%m-%d %H:%M:%S.%f"),
        "until": until.strftime("%Y-%m-%d %H:%M:%S.%f"),
    }
    where = "user_id=:user_id AND created_at>=:since AND created_at<:until"
    summary = dict(
        session.execute(
            text(f"""
        SELECT COUNT(*) AS total_runs,
               COALESCE(SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END),0) AS successful_runs,
               COALESCE(SUM(CASE WHEN cache_hit THEN 1 ELSE 0 END),0) AS cache_hits,
               COALESCE(SUM(llm_calls),0) AS llm_calls,
               COALESCE(SUM(repair_count),0) AS repair_count,
               ROUND(AVG(duration_ms),2) AS avg_duration_ms
        FROM ai_match_runs WHERE {where}
    """),
            params,
        )
        .mappings()
        .one()
    )
    total = summary["total_runs"]
    summary["success_rate"] = round(summary["successful_runs"] / total, 4) if total else None
    summary["cache_hit_rate"] = round(summary["cache_hits"] / total, 4) if total else None
    failures = [
        dict(r)
        for r in session.execute(
            text(f"""
        SELECT failure_kind, COUNT(*) AS count FROM ai_match_runs
        WHERE {where} AND status='fallback'
        GROUP BY failure_kind ORDER BY count DESC, failure_kind
    """),
            params,
        ).mappings()
    ]
    # Latest score per position prevents repeated resume/JD versions biasing the average.
    # Resolve the public keys through the platform-aware repository. Joining on a
    # raw external ID would attribute a score to a different platform's industry.
    latest = dict(
        session.execute(
            text("""
        WITH ranked_scores AS (
            SELECT position_id, score,
                   ROW_NUMBER() OVER (PARTITION BY position_id ORDER BY generated_at DESC,id DESC) AS rn
            FROM ai_match_results
            WHERE user_id=:user_id AND generated_at>=:since AND generated_at<:until
        )
        SELECT position_id, score FROM ranked_scores WHERE rn=1
    """),
            params,
        ).all()
    )
    jobs = PositionRepository(session).get_by_ids(list(latest))
    industries_by_key = {job.key: job.industry for job in jobs}
    by_industry = defaultdict(list)
    for key, score in latest.items():
        by_industry[industries_by_key.get(key) or "未分类"].append(score)
    industries = [
        {
            "industry": industry,
            "positions": len(scores),
            "avg_score": round(sum(scores) / len(scores), 2),
        }
        for industry, scores in sorted(by_industry.items(), key=lambda item: (-len(item[1]), item[0]))
    ]
    recent = []
    for row in session.execute(
        text(f"""
        SELECT run_id,position_id,status,failure_kind,cache_hit,duration_ms,llm_calls,repair_count,
               stages_json,created_at
        FROM ai_match_runs WHERE {where} ORDER BY created_at DESC,run_id DESC LIMIT 20
    """),
        params,
    ).mappings():
        item = dict(row)
        item["stages"] = json.loads(item.pop("stages_json"))
        item["cache_hit"] = bool(item["cache_hit"])
        recent.append(item)
    return {
        "window": {
            "since": since.isoformat(),
            "until": until.isoformat(),
            "end_exclusive": True,
            "run_retention": settings.ai_call_log_capacity,
        },
        "summary": summary,
        "failures": failures,
        "score_by_industry": industries,
        "recent_runs": recent,
    }
