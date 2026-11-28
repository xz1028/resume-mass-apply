from datetime import datetime, timedelta
from sqlalchemy import event, text
from app.ai.models import AiMatchRunRow


def test_summary_and_failures_use_one_sqlite_snapshot_during_concurrent_write(
    client, test_env
):
    with test_env.database.session() as session:
        session.add(
            AiMatchRunRow(
                user_id="local_user",
                position_id="p1",
                status="ok",
                stages_json="[]",
                created_at=datetime.now(),
            )
        )
        session.commit()
    inserted = False

    def write_after_summary(conn, cursor, statement, parameters, context, many):
        nonlocal inserted
        if "AS total_runs" not in statement or inserted:
            return
        inserted = True
        with test_env.database.engine.begin() as writer:
            writer.execute(
                text("""INSERT INTO ai_match_runs
                (run_id,user_id,position_id,status,failure_kind,cache_hit,duration_ms,llm_calls,
                 repair_count,stages_json,created_at)
                VALUES ('concurrent','local_user','p2','fallback','bad_format',0,0,1,0,'[]',:now)
            """),
                {"now": datetime.now() - timedelta(seconds=10)},
            )

    event.listen(test_env.database.engine, "after_cursor_execute", write_after_summary)
    try:
        response = client.get("/api/v1/ai/matching-analytics").json()
    finally:
        event.remove(
            test_env.database.engine, "after_cursor_execute", write_after_summary
        )
    assert inserted
    assert response["summary"]["total_runs"] == 1
    assert response["failures"] == [] and len(response["recent_runs"]) == 1
