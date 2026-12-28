
import io
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import fitz
import pytest
from docx import Document
from sqlalchemy import select

from app.ai import tasks
from app.ai.models import AiMatchRunRow
from app.config import DEFAULT_USER_ID as USER, settings
from app.domain.models import JobIntention
from app.matching.engine import WeightedFactorEngine
from app.parsers.resume_parser import ResumeRawText
from app.platforms.spi import PlatformUnavailableError
from app.real_platform.adapters import page_exec as page_ops
from app.real_platform.pages import boss, job51, zhilian
from app.services.delivery_service import build_delivery_service
from tests.integration.test_full_flow import (
    setup_positions,
    fetch_positions,
    confirm_and_execute,
)
from tests.unit.test_matching_workflow import workflow_env  # noqa: F401


def initialize(client, env, fmt="pdf"):
    text = (
        "Python SQL FastAPI data pipelines and model testing. " * 10
    ) + "user@example.com"
    if fmt == "pdf":
        with fitz.open() as pdf:
            page = pdf.new_page()
            assert page.insert_textbox((30, 30, 550, 780), text) >= 0
            data = pdf.tobytes()
    else:
        doc = Document()
        doc.add_paragraph(text)
        stream = io.BytesIO()
        doc.save(stream)
        data = stream.getvalue()
    response = client.post("/api/v1/resumes", files={"file": (f"sample.{fmt}", data)})
    assert response.status_code == 200, response.text
    set_city(client, "深圳")
    auth = client.post(
        "/api/v1/platforms/mock_platform/authorization",
        json={"credential": "valid-token"},
    )
    assert auth.status_code == 200
    setup_positions(env.mock)
    assert fetch_positions(env)["mock_platform"]["fetched"] == 3


def set_city(client, city):
    response = client.put(
        "/api/v1/profile",
        json={
            "user_id": USER,
            "contact": {"email": "user@example.com"},
            "intention": {"city": city},
        },
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("fmt", ["pdf", "docx"])
@pytest.mark.asyncio
async def test_uploaded_resume_reaches_model(client, test_env, workflow_env, fmt):
    session, _, model = workflow_env
    initialize(client, test_env, fmt)
    model.replies = ['{"score":82,"reason":"Python"}'] * 3
    orchestrator = tasks.AiTaskOrchestrator(session)
    task = await orchestrator.create_matching_task(top_n=3)
    assert task["status"] == "running", task
    await tasks._running_tasks[task["task_id"]]
    session.expire_all()
    runs = list(session.scalars(select(AiMatchRunRow)))
    print(fmt, len(model.calls), [(r.status, r.failure_kind) for r in runs])
    assert len(model.calls) == 3
    assert "user@example.com" not in str(model.calls)
    assert len(orchestrator.matching_task_result(task["task_id"])["items"]) == 3


def test_poll_after_upload(client, test_env, workflow_env):
    session, _, _ = workflow_env
    initialize(client, test_env)
    repo = tasks.AiBatchTaskRepository(session)
    row = repo.create(kind="match", user_id=USER, top_n=3, total=3)
    repo.set_status(row.task_id, "running")
    session.commit()
    assert (
        tasks.AiTaskOrchestrator(session).matching_task_result(row.task_id)["status"]
        == "running"
    )


def test_limit_is_enforced_at_confirm(client, test_env, monkeypatch):
    from app.api.v1.errors import DailyLimitReachedError

    initialize(client, test_env)
    monkeypatch.setattr(settings, "daily_delivery_limit", 1)
    with test_env.database.session() as session:
        svc = build_delivery_service(session)
        ids = [
            svc.create_task(USER, position_ids=[p])["task"].task_id
            for p in ("p1", "p2")
        ]
    for task_id in ids:
        try:
            confirm_and_execute(test_env, task_id)
        except DailyLimitReachedError:
            break
    assert len(test_env.mock.submitted) == 1


def test_city_change_updates_recommendations(client, test_env):
    initialize(client, test_env)

    def scores():
        return {
            i["position_id"]: i["match_score"]
            for i in client.get("/api/v1/recommendations").json()["items"]
        }

    before = scores()
    set_city(client, "上海")
    after = scores()
    print("深圳", before, "上海", after)
    assert after["p2"] < before["p2"] and after["p3"] > before["p3"]


def test_unrelated_skill_does_not_lower_match():
    engine = WeightedFactorEngine(intention=JobIntention(city="深圳"))
    job = NS(
        title="Python 后端工程师",
        experience_req="3-5年",
        industry="互联网",
        city="深圳",
        salary_min=18000,
        salary_max=30000,
    )

    def score(skills):
        profile = engine.build_resume_profile(ResumeRawText(skills + " 3年经验", True))
        return engine.compute_score(profile, job).value

    assert score("Python SQL Docker Linux") >= score("Python")


def test_unrelated_interview_does_not_change_status():
    assert (
        page_ops._match_status("岗位 A123 面试邀请", "B456", boss.STATUS_LABEL_MAP)
        is None
    )


def test_missing_send_controls_do_not_mean_success(monkeypatch):
    page = MagicMock()
    page.locator.side_effect = lambda selector: NS(
        count=lambda: int(selector == boss.CHAT_BUTTON_SELECTORS[0]), first=MagicMock()
    )
    monkeypatch.setattr(page_ops, "_check_page_signals", lambda *_: None)
    try:
        result = page_ops._apply_boss_chat(
            NS(pages=boss), page, NS(position_id="123", title="Python"), None
        )
    except PlatformUnavailableError:
        return
    assert not result.success


@pytest.mark.parametrize("platform", [zhilian, job51], ids=["zhilian", "job51"])
def test_submission_has_a_detail_url(platform):
    class StopNavigation(Exception):
        pass

    page = MagicMock()
    page.goto.side_effect = StopNavigation
    payload = dict(position=NS(position_id="123"), resume_file=None, contact=None)
    with pytest.raises(StopNavigation):
        page_ops._execute_submit(NS(pages=platform), page, NS(payload=payload))
    assert page.goto.call_args.args[0].startswith("https://")


def test_boss_detail_url_round_trip(monkeypatch):
    adapter = NS(
        pages=boss, platform_id=boss.PLATFORM_ID, derive_expire=lambda days: days
    )
    page = MagicMock()
    card = MagicMock()
    url = "https://www.zhipin.com/job_detail/test123.html"
    card.locator.return_value.first.get_attribute.return_value = url + "?example=1"
    card.locator.return_value.first.inner_text.return_value = "Python"
    container = MagicMock()
    container.locator.return_value.count.return_value = 1
    container.locator.return_value.all.return_value = [card]
    monkeypatch.setattr(page_ops, "_first", lambda *_: container)
    monkeypatch.setattr(page_ops, "_check_page_signals", lambda *_: None)
    monkeypatch.setattr(page_ops, "_ensure_login", lambda *_: None)
    command = NS(
        payload=dict(intent=JobIntention(), search_url="https://example.invalid/")
    )
    position = NS(**page_ops._execute_fetch(adapter, page, command)[0])
    assert page_ops._detail_url(adapter, position) == url


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1-2万/月", (10000, 20000)),
        ("8000-12000元/月", (8000, 12000)),
        ("15-25K·13薪", (15000, 25000)),
    ],
)
def test_salary_monthly_yuan(raw, expected):
    assert page_ops._parse_salary(raw) == expected


def test_confirm_keeps_exact_positions_from_preview(client, test_env):
    """预览后另一个平台新增同号岗位，确认时不能扩大投递范围。"""
    from dataclasses import replace
    from app.repositories.repos import PositionRepository, RecordRepository

    initialize(client, test_env)
    with test_env.database.session() as session:
        svc = build_delivery_service(session)
        result = svc.create_task(USER, position_ids=["p1"])
        assert result["checklist"]["position_count"] == 1
        task_id = result["task"].task_id
        repo = PositionRepository(session)
        repo.upsert(
            replace(repo.get("p1"), platform_id="other_fixture", company="Other")
        )
        session.commit()
        svc.confirm_task(USER, task_id)
        records = RecordRepository(session).list_by_task(task_id)
        assert [(r.platform_id, r.position_id) for r in records] == [
            ("mock_platform", "p1")
        ]
