from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from dataclasses import replace

import pytest

from app.config import DEFAULT_USER_ID as USER, settings
from app.api.v1.errors import AppError
from app.repositories.repos import PositionRepository, RecordRepository
from app.services.delivery_service import build_delivery_service
from tests.integration.test_review import initialize


@pytest.mark.parametrize("same,second", [(True, "p1"), (False, "p1"), (False, "p2")])
def test_confirm_concurrently(client, test_env, monkeypatch, same, second):
    initialize(client, test_env)
    monkeypatch.setattr(settings, "daily_delivery_limit", 1 if second == "p2" else 10)
    with test_env.database.session() as s:
        svc = build_delivery_service(s)
        a = svc.create_task(USER, ["p1"])["task"].task_id
        b = a if same else svc.create_task(USER, [second])["task"].task_id
    barrier = Barrier(2)

    def confirm(t):
        with test_env.database.session() as s:
            barrier.wait(timeout=5)
            try:
                build_delivery_service(s).confirm_task(USER, t)
                return True
            except AppError as err:
                assert err.http_status == 409
                return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(confirm, [a, b])) == 1
    with test_env.database.session() as s:
        assert RecordRepository(s).count_today(USER) == 1


def test_position_roundtrip(client, test_env):
    initialize(client, test_env)
    with test_env.database.session() as s:
        repo = PositionRepository(s)
        repo.upsert(replace(repo.get("p1"), platform_id="other", company="Company B"))
        s.commit()
    jobs = client.get("/api/v1/positions").json()["items"]
    assert len({j["position_id"] for j in jobs}) == 4
    selected = next(j["position_id"] for j in jobs if j["platform_id"] == "other")
    with test_env.database.session() as s:
        svc = build_delivery_service(s)
        task = svc.create_task(USER, [selected])["task"]
        svc.confirm_task(USER, task.task_id)
        assert [
            r.platform_id for r in RecordRepository(s).list_by_task(task.task_id)
        ] == ["other"]


def test_old_database_additive_migration(test_env):
    from app.main import _ensure_position_jd_columns
    from sqlalchemy import create_engine

    with create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE job_positions(id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO job_positions VALUES(5)")
        for _ in range(2):
            _ensure_position_jd_columns(conn)
        columns = {
            r[1] for r in conn.exec_driver_sql("PRAGMA table_info(job_positions)")
        }
        assert {"detail_url", "signals", "jd_text", "jd_fetched_at"} <= columns
        assert conn.exec_driver_sql("SELECT id FROM job_positions").scalar() == 5


def test_changed_job_requires_new_preview(client, test_env):
    initialize(client, test_env)
    with test_env.database.session() as s:
        svc = build_delivery_service(s)
        task = svc.create_task(USER, ["p1"])["task"]
        repo = PositionRepository(s)
        repo.upsert(replace(repo.get("p1"), company="Changed"))
        s.commit()
        with pytest.raises(AppError) as exc:
            svc.confirm_task(USER, task.task_id)
        assert exc.value.http_status == 409
        assert RecordRepository(s).count_today(USER) == 0


@pytest.mark.parametrize("outcome", ["unverified", "messaged", "contacted"])
def test_no_false_delivery_or_automatic_resend(client, test_env, monkeypatch, outcome):
    from types import SimpleNamespace
    from tests.integration.test_full_flow import confirm_and_execute

    initialize(client, test_env)
    monkeypatch.setattr(
        test_env.mock,
        "submit_application",
        lambda *args: SimpleNamespace(
            outcome=outcome,
            success=outcome != "unverified",
            platform_record_ref="mock:p1",
            failure_reason=None,
        ),
    )
    with test_env.database.session() as s:
        tid = build_delivery_service(s).create_task(USER, ["p1"])["task"].task_id
    confirm_and_execute(test_env, tid)
    with test_env.database.session() as s:
        record = RecordRepository(s).list_by_task(tid)[0]
        assert record.status.value == outcome and record.delivered_at is None
        with pytest.raises(AppError):
            build_delivery_service(s).create_task(USER, ["p1"])


def test_demo_runtime_without_dev_pdf_writer(monkeypatch):
    import sys
    from app.services.demo_mode_service import generate_demo_resume_pdf
    from app.parsers.resume_parser import DefaultResumeParser

    for name in ("fitz", "pymupdf"):
        monkeypatch.setitem(sys.modules, name, None)
    raw = DefaultResumeParser().extract_text(
        "sample.pdf", "pdf", generate_demo_resume_pdf()
    )
    assert "工作经历" in raw.text and "Python" in raw.text


def test_synthetic_real_platform_cards_never_submit(client, test_env):
    from app.services.demo_mode_service import DEMO_CROSS_PLATFORM_POSITIONS
    from app.domain.identity import position_key

    initialize(client, test_env)
    platform, job, *_ = DEMO_CROSS_PLATFORM_POSITIONS[0]
    with test_env.database.session() as s:
        repo = PositionRepository(s)
        repo.upsert(replace(repo.get("p1"), position_id=job, platform_id=platform))
        s.commit()
        with pytest.raises(AppError):
            build_delivery_service(s).create_task(USER, [position_key(platform, job)])


def test_waiting_claims_token_before_send(client, test_env, monkeypatch):
    from tests.integration.test_full_flow import confirm_and_execute

    initialize(client, test_env)
    checks = []

    def wait(platform):
        checks.append(platform)
        return 0.001 if len(checks) == 1 else 0

    import app.infra.rate_limiter as limiter

    monkeypatch.setattr(limiter.get_rate_limiters(), "wait_time", wait)
    with test_env.database.session() as s:
        task = build_delivery_service(s).create_task(USER, ["p1"])["task"]
    confirm_and_execute(test_env, task.task_id)
    assert len(checks) == 2


def test_changed_target_during_execution_is_not_sent(client, test_env):
    import asyncio

    initialize(client, test_env)
    with test_env.database.session() as s:
        svc = build_delivery_service(s)
        tid = svc.create_task(USER, ["p1"])["task"].task_id
        svc.confirm_task(USER, tid)
        repo = PositionRepository(s)
        repo.upsert(replace(repo.get("p1"), company="Unexpected"))
        s.commit()
        asyncio.run(svc.execute_task(tid))
        assert not test_env.mock.submitted
        assert RecordRepository(s).list_by_task(tid)[0].status.value == "failed"
