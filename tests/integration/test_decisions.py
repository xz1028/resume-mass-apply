import io
from dataclasses import replace
from docx import Document
import pytest

from app.repositories.repos import PositionRepository, RecordRepository
from tests.integration.test_review import initialize
from tests.integration.test_full_flow import confirm_and_execute

BOARD = "/api/v1/decisions"


@pytest.fixture
def alternatives(client, test_env):
    initialize(client, test_env)
    doc = Document()
    doc.add_paragraph("Java Spring 开发，参与 Spring Boot 与 Kafka 项目。3年经验")
    stream = io.BytesIO()
    doc.save(stream)
    cv = client.post(
        "/api/v1/resumes", files={"file": ("java.docx", stream.getvalue())}
    ).json()
    with test_env.database.session() as s:
        repo = PositionRepository(s)
        j = replace(
            repo.get("p1"), jd_text="要求熟悉 Java 和 Spring，具备 Docker 经验优先。"
        )
        repo.upsert(j)
        repo.upsert(replace(j, platform_id="second", signals={"is_headhunter": True}))
        s.commit()
    return cv["resume_id"]


def test_routing_and_grouping(client, alternatives):
    response = client.get(BOARD)
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    j = next(j for j in data["items"] if "Java" in j["title"])
    assert j["resume_id"] == alternatives
    assert len(j["sources"]) == 2
    assert len(j["versions"]) == 2
    assert any("Java" in text for text in j["evidence"].values())
    assert (
        client.get(BOARD, params={"strict": True, "hide_agencies": True}).json()[
            "total"
        ]
        == 2
    )
    assert client.get(BOARD, params={"resume_id": "gone"}).status_code == 404
    assert client.get(BOARD, params={"query": "Python"}).json()["total"] == 1


def test_version_locked_and_outcomes(client, test_env, alternatives):
    resp = client.post(
        "/api/v1/delivery-tasks",
        json={"position_ids": ["p1"], "resume_id": alternatives},
    )
    assert resp.json()["checklist"]["resume_name"] == "java.docx"
    tid = resp.json()["task"]["task_id"]
    confirm_and_execute(test_env, tid)
    with test_env.database.session() as s:
        rec = RecordRepository(s).list_by_task(tid)[0]
        assert rec.resume_snapshot.name == "java.docx"
    path = f"/api/v1/delivery-records/{rec.record_id}/feedback"
    assert client.put(path, json={"status": "unknown_event"}).status_code == 422
    assert client.put(path, json={"status": "no_reply"}).status_code == 200
    assert client.get("/api/v1/outcomes").json()["summary"]["no_reply"] == 1
    assert client.put(path, json={"status": "interview_invited"}).status_code == 200
    result = client.get("/api/v1/outcomes").json()
    assert result["summary"]["interviews"] == result["summary"]["total"] == 1
    assert result["summary"]["no_reply"] == 0
    assert "java.docx" in result["groups"]["resume"][0]["label"]
    assert result["groups"]["greeting"][0]["label"] == "默认模板"
    assert result["groups"]["score"][0]["label"] != "未知"
    assert client.put(path, json={"status": "unverified"}).status_code == 200
    assert client.get("/api/v1/outcomes").json()["summary"]["sent"] == 0
    assert (
        client.post(
            "/api/v1/delivery-tasks",
            json={"position_ids": ["p1"], "resume_id": "missing"},
        ).status_code
        == 404
    )


def test_empty_and_explicit_rerank(client, test_env, alternatives):
    assert client.get("/api/v1/outcomes").json()["summary"]["interview_rate"] is None
    r = client.post(
        BOARD + "/rerank",
        json={"pairs": [{"position_id": "p1", "resume_id": alternatives}]},
    )
    assert r.status_code == 200 and r.json()["items"][0]["status"] == "fallback"
    assert test_env.mock.submitted == []
    assert (
        client.post(
            BOARD + "/rerank",
            json={"pairs": [{"position_id": "missing", "resume_id": alternatives}]},
        ).status_code
        == 404
    )


def test_manual_jd_is_local_and_recomputed(client, alternatives):
    r = client.put(
        BOARD + "/jd", json={"position_id": "p2", "jd": "岗位要求：Java Spring Kafka"}
    )
    assert r.status_code == 200
    job = client.get(BOARD, params={"query": "Python"}).json()["items"][0]
    assert job["resume_id"] == alternatives
    assert "java" in [k.lower() for k in job["required"]]
