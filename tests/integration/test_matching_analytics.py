from datetime import datetime, timedelta
from app.ai.models import AiMatchResultRow
from app.repositories.orm import JobPositionRow


def test_analytics_empty_is_not_reported_as_perfect_quality(client):
    response = client.get("/api/v1/ai/matching-analytics")
    assert response.status_code == 200
    data = response.json()
    assert data["summary"]["total_runs"] == 0
    assert data["summary"]["success_rate"] is None
    assert data["score_by_industry"] == [] and data["recent_runs"] == []


def test_analytics_joins_latest_position_score_and_scopes_user(client, test_env):
    from app.ai.models import AiMatchRunRow

    now = datetime.now()
    with test_env.database.session() as s:
        s.add(
            JobPositionRow(
                position_id="p1",
                platform_id="mock_platform",
                title="Python",
                company="A",
                city="长沙",
                industry="软件",
                publish_expire_at=now + timedelta(days=30),
                fetched_at=now,
            )
        )
        for score, when, user in [
            (10, now - timedelta(hours=1), "local_user"),
            (80, now, "local_user"),
            (0, now, "other"),
        ]:
            s.add(
                AiMatchResultRow(
                    user_id=user,
                    resume_hash=str(score),
                    position_id="p1",
                    jd_hash="jd",
                    score=score,
                    reason="not returned",
                    generated_at=when,
                )
            )
        for status, cache, failure, user in [
            ("ok", False, "", "local_user"),
            ("ok", True, "", "local_user"),
            ("fallback", False, "bad_format", "local_user"),
            ("fallback", False, "timeout", "other"),
        ]:
            s.add(
                AiMatchRunRow(
                    user_id=user,
                    position_id="p1",
                    status=status,
                    cache_hit=cache,
                    failure_kind=failure,
                    duration_ms=100,
                    llm_calls=0 if cache else 1,
                    repair_count=0,
                    stages_json="[]",
                    created_at=now,
                )
            )
        s.commit()
    r = client.get("/api/v1/ai/matching-analytics").json()
    assert r["summary"]["total_runs"] == 3 and r["summary"]["success_rate"] == 0.6667
    assert r["summary"]["cache_hit_rate"] == 0.3333
    assert r["failures"] == [{"failure_kind": "bad_format", "count": 1}]
    assert r["score_by_industry"] == [
        {"industry": "软件", "positions": 1, "avg_score": 80.0}
    ]
    assert len(r["recent_runs"]) == 3
    assert all("reason" not in x and "user_id" not in x for x in r["recent_runs"])


def test_analytics_validates_time_bounds(client):
    assert (
        client.get(
            "/api/v1/ai/matching-analytics",
            params={"since": "2026-12-01", "until": "2026-11-01"},
        ).status_code
        == 422
    )
    assert (
        client.get("/api/v1/ai/matching-analytics", params={"days": 0}).status_code
        == 422
    )
