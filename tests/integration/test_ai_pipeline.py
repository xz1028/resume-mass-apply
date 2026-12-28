"""真实上传/解析/缓存及确认前沟通，模型和平台均为离线替身。"""

import io
from dataclasses import replace
from datetime import datetime, timedelta

import fitz
import pytest
from docx import Document
from sqlalchemy import select, update

from app.ai import prompts, tasks
from app.ai.ai_settings import AiSettings
from app.ai.effective import overlay_effective_scores
from app.ai.greeting import service as greetings
from app.ai.models import AiGreetingRow, AiMatchResultRow, AiModelConfigRow
from app.api.v1.errors import InvalidParamError
from app.config import DEFAULT_USER_ID as USER
from app.repositories.repos import PositionRepository, ResumeRepository
from app.services.delivery_service import build_delivery_service
from tests.integration.test_review import initialize
from tests.unit import test_matching_workflow

workflow_env = test_matching_workflow.workflow_env


def upload_docx(client, content):
    doc = Document()
    doc.add_paragraph(content)
    stream = io.BytesIO()
    doc.save(stream)
    response = client.post("/api/v1/resumes", files={"file": ("other.docx", stream.getvalue())})
    assert response.status_code == 200
    return response.json()["resume_id"]


def make_default(client, resume_id):
    assert client.put(f"/api/v1/resumes/{resume_id}/default").status_code == 200


@pytest.mark.parametrize("kind", ["scan", "empty"])
async def test_missing_text_is_explained_without_model_call(client, test_env, workflow_env, kind):
    session, _, model = workflow_env
    initialize(client, test_env)
    if kind == "scan":
        with fitz.open() as pdf:
            page = pdf.new_page()
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
            image.clear_with(200)
            page.insert_image(page.rect, pixmap=image)
            response = client.post("/api/v1/resumes", files={"file": ("scan.pdf", pdf.tobytes())})
        resume_id = response.json()["resume_id"]
    else:
        resume_id = upload_docx(client, "   ")
    make_default(client, resume_id)
    orchestrator = tasks.AiTaskOrchestrator(session)
    response = await orchestrator.create_matching_task()
    assert response["status"] == "rejected" and "更换" in response["degrade_message"]
    delivery = build_delivery_service(session).create_task(USER, position_ids=["p1"])["task"]
    job = await orchestrator.prepare_greetings(delivery.task_id)
    await tasks._running_tasks[job["task_id"]]
    data = client.get(f"/api/v1/ai/delivery-tasks/{delivery.task_id}/greetings").json()
    assert data["status"] == "rejected" and "更换" in data["degrade_message"]
    assert data["items"][0]["source"] == "template"
    assert not model.calls


async def test_rerank_keeps_order_versions_platforms_and_privacy(client, workflow_env):
    session, position, model = workflow_env
    resume_id = upload_docx(client, "Python SQL Linux. " * 20 + "13800138000 user@example.com")
    second = upload_docx(client, "Python SQL Linux. " * 20 + "13800138000 user@example.com")
    position.jd_text = "Python 招聘，联系 hr@example.org"
    other = replace(position, platform_id="other")
    model.replies = [
        '{"score":72,"reason":"Python"}',
        '{"score":34,"reason":"SQL"}',
        '{"score":63,"reason":"Linux"}',
    ]
    pairs = [
        (position, resume_id),
        (other, resume_id),
        (position, "missing"),
        (position, second),
        (position, resume_id),
    ]
    out = await tasks.rerank(session, USER, pairs)
    assert [item["ai_score"] for item in out] == [72, 34, None, 63, 72]
    assert out[2]["status"] == "fallback"
    assert "删除" in out[2]["degrade_message"]
    assert len(model.calls) == 3
    assert "13800138000" not in str(model.calls) and "@example." not in str(model.calls)
    assert set(session.scalars(select(AiMatchResultRow.position_id))) == {position.key, other.key}
    items = [{"position": position, "match_score": 1}, {"position": other, "match_score": 2}]
    overlay_effective_scores(session, USER, items, second)
    assert [item["effective_score"] for item in items] == [63, 2]


@pytest.mark.parametrize("change", ["jd", "ttl", "prompt", "model", "privacy", "resume", "off"])
async def test_poll_and_selection_reject_stale_scores(
    client, test_env, workflow_env, monkeypatch, change
):
    session, _, model = workflow_env
    initialize(client, test_env)
    service = tasks.AiTaskOrchestrator(session)
    model.replies = ['{"score":83,"reason":"Python"}'] * 3
    job = await service.create_matching_task(3)
    await tasks._running_tasks[job["task_id"]]
    session.expire_all()
    url = f"/api/v1/ai/matching-tasks/{job['task_id']}"
    assert len(client.get(url).json()["items"]) == 3
    positions = PositionRepository(session)
    item = {"position": positions.get("p1"), "match_score": 37}
    overlay_effective_scores(session, USER, [item])
    assert item["effective_score"] == 83
    if change == "jd":
        item["position"] = positions.upsert(replace(item["position"], jd_text="Different JD"))
    elif change == "ttl":
        session.execute(
            update(AiMatchResultRow).values(generated_at=datetime.now() - timedelta(days=366))
        )
    elif change == "prompt":
        monkeypatch.setattr(prompts, "MATCH_SYSTEM_PROMPT", "changed")
    elif change == "model":
        session.execute(update(AiModelConfigRow).values(model_name="changed"))
    elif change == "privacy":
        AiSettings(session).set("ai_jd_truncate_limit", 99)
    elif change == "resume":
        make_default(client, upload_docx(client, "Java. " * 60))
    elif change == "off":
        AiSettings(session).set("ai_enabled", False)
    session.commit()
    overlay_effective_scores(session, USER, [item])
    assert item["effective_score"] == 37
    items = client.get(url).json()["items"]
    assert len(items) == (2 if change == "jd" else 0)
    assert all(result["position_id"] != "p1" for result in items)
    assert len(model.calls) == 3


async def prepare(session, task):
    orchestrator = tasks.AiTaskOrchestrator(session)
    job = await orchestrator.prepare_greetings(task.task_id)
    await tasks._running_tasks[job["task_id"]]
    session.expire_all()
    return greetings.GreetingService(session).list_for_task(task.task_id)


async def test_greetings_pin_task_version_cache_and_edits(client, test_env, workflow_env, monkeypatch):
    session, _, model = workflow_env
    monkeypatch.setattr(greetings, "get_llm_client", lambda: model)
    initialize(client, test_env)
    default = ResumeRepository(session).get_default(USER)
    delivery = build_delivery_service(session)
    first = delivery.create_task(USER, position_ids=["p1"])["task"]
    second = delivery.create_task(USER, position_ids=["p1"])["task"]
    make_default(client, upload_docx(client, "DO_NOT_SEND " * 30))
    model.replies = ["您好，想了解团队的 Python 项目。"]
    item = (await prepare(session, first))[0]
    assert item["source"] == "ai"
    assert "Python" in str(model.calls) and "DO_NOT_SEND" not in str(model.calls)
    assert "user@example.com" not in str(model.calls)
    service = greetings.GreetingService(session)
    service.edit(first.task_id, "p1", "您好，可以聊聊吗？")
    assert (await prepare(session, second))[0] == item
    assert service.final_greeting(first.task_id, "p1") == "您好，可以聊聊吗？"
    assert service.final_greeting(second.task_id, "p1") == item["text"]
    assert len(model.calls) == 1
    with pytest.raises(InvalidParamError):
        service.edit(first.task_id, "p2", "您好")
    with pytest.raises(InvalidParamError):
        service.edit(first.task_id, "p1", "已随消息附上简历，请查收")
    session.execute(update(AiGreetingRow).values(generated_at=datetime.now() - timedelta(days=366)))
    session.commit()
    assert service.list_for_task(second.task_id)[0]["source"] == "template"
    assert service.final_greeting(first.task_id, "p1") == "您好，可以聊聊吗？"
    assert first.resume_id == default.resume_id


async def test_no_unverified_attachment_claims(client, test_env, workflow_env, monkeypatch):
    session, _, model = workflow_env
    monkeypatch.setattr(greetings, "get_llm_client", lambda: model)
    initialize(client, test_env)
    task = build_delivery_service(session).create_task(USER, position_ids=["p1"])["task"]
    model.replies = ["您好，我的简历已随消息附上，感谢查阅！"]
    item = (await prepare(session, task))[0]
    assert item["source"] == "template" and "附" not in item["text"]
    assert greetings.GreetingService(session).final_greeting(task.task_id, "p1") == item["text"]
    assert len(model.calls) == 1


async def test_model_cannot_turn_job_requirements_into_resume_evidence(client, workflow_env):
    session, position, model = workflow_env
    resume_id = upload_docx(client, "Python SQL Linux. " * 20)
    position.jd_text = "要求熟悉 Scala"
    model.replies = [
        '{"score":94,"reason":"简历「熟悉 Scala」"}',
        '{"score":38,"reason":"简历「Python SQL」，待确认『熟悉 Scala』"}',
    ]
    pairs = [(position, resume_id)] * 2
    first, second = await tasks.rerank(session, USER, pairs)
    assert first["status"] == "fallback" and "引文" in first["degrade_message"]
    assert second["ai_score"] == 38 and second["reason"] == "简历「Python SQL」，待确认『熟悉 Scala』"
    assert list(session.scalars(select(AiMatchResultRow.score))) == [38]


async def test_poll_does_not_reuse_rescored_rows(client, test_env, workflow_env):
    session, _, model = workflow_env
    initialize(client, test_env)
    service = tasks.AiTaskOrchestrator(session)
    model.replies = ['{"score":84,"reason":"Python"}', '{"score":23,"reason":"Python"}']
    old = await service.create_matching_task(1)
    await tasks._running_tasks[old["task_id"]]
    session.execute(update(AiMatchResultRow).values(generated_at=datetime.now() - timedelta(days=366)))
    session.commit()
    new = await service.create_matching_task(1)
    await tasks._running_tasks[new["task_id"]]
    assert service.matching_task_result(new["task_id"])["items"][0]["ai_score"] == 23
    assert service.matching_task_result(old["task_id"])["items"] == []


async def test_analytics_keeps_same_number_on_two_platforms_separate(client, workflow_env):
    session, position, model = workflow_env
    resume_id = upload_docx(client, "Python SQL Linux. " * 20)
    position.jd_text = "Python"
    other = replace(position, platform_id="local_fixture", industry="电气")
    for job in (position, other):
        PositionRepository(session).upsert(job)
    session.commit()
    model.replies = ['{"score":72,"reason":"Python"}', '{"score":33,"reason":"Python"}']
    await tasks.rerank(session, USER, [(position, resume_id), (other, resume_id)])
    stats = client.get("/api/v1/ai/matching-analytics").json()
    assert {row["industry"]: row["avg_score"] for row in stats["score_by_industry"]} == {
        "电气": 33,
        "软件": 72,
    }


async def test_explicit_greeting_version_and_same_id_other_platform(
    client, test_env, workflow_env, monkeypatch
):
    session, _, model = workflow_env
    monkeypatch.setattr(greetings, "get_llm_client", lambda: model)
    initialize(client, test_env)
    selected = upload_docx(client, "Embedded C PLC project. " * 15 + " +86 138-0013-8000")
    repo = PositionRepository(session)
    other = repo.upsert(replace(repo.get("p1"), platform_id="boss_zhipin", jd_text="PLC 设计"))
    session.commit()
    task = build_delivery_service(session).create_task(
        USER, position_ids=["p1", other.key], resume_id=selected
    )["task"]
    model.replies = ["您好，想了解项目方向。", "您好，期待沟通。"]
    items = await prepare(session, task)
    assert {item["position_id"] for item in items} == {"p1", other.key}
    assert len(model.calls) == 2
    assert all("Embedded C" in str(call) and "FastAPI" not in str(call) for call in model.calls)
    assert "138-0013" not in str(model.calls)
    service = greetings.GreetingService(session)
    service.edit(task.task_id, other.key, "您好，有意了解 PLC 方向。")
    assert service.final_greeting(task.task_id, other.key) == "您好，有意了解 PLC 方向。"
    assert service.final_greeting(task.task_id, "p1") == items[0]["text"]


async def test_privacy_change_during_jd_fetch_cancels_prepared_input(client, workflow_env, monkeypatch):
    from app.ai.matching import workflow

    session, position, model = workflow_env
    selected = upload_docx(client, "Embedded C project. " * 15 + " user@example.com")
    AiSettings(session).set("ai_send_full_resume", True)

    async def switch_privacy(session, position, options):
        options.set("ai_send_full_resume", False)
        return "Embedded C requirements", False

    monkeypatch.setattr(workflow, "fetch_jd", switch_privacy)
    item = (await tasks.rerank(session, USER, [(position, selected)]))[0]
    assert item["status"] == "fallback" and "隐私" in item["degrade_message"]
    assert model.calls == []
