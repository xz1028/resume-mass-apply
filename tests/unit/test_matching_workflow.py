"""Match validation and real graph execution; only the external LLM is scripted."""

from datetime import datetime, timedelta
import json

import pytest
from sqlalchemy import select

from app.ai.config.service import ModelConfigService
from app.ai.llm.client import LlmCallError, OpenAICompatClient
from app.ai.matching import service as matching
from app.ai.models import AiMatchResultRow, FailureKind
from app.domain.models import JobPosition


@pytest.mark.parametrize(
    "content",
    [
        '{"score":100.9,"reason":"x"}',
        '{"score":-0.9,"reason":"x"}',
        '{"score":NaN,"reason":"x"}',
        '{"score":Infinity,"reason":"x"}',
        '{"score":80,"reason":{"claim":"x"}}',
        '{"score":80,"reason":["x"]}',
        '{"score":80,"reason":true}',
        '{"score":80,"reason":123}',
        '{"score":true,"reason":"x"}',
        '{"score":80.5,"reason":"x"}',
        '{"score":70,"score":90,"reason":"x"}',
        '{"score":80,"reason":{"score":99,"reason":"nested"}}',
        '[{"score":80,"reason":"array"}]',
    ],
)
def test_rejects_invalid_scores_without_coercion_or_crash(content):
    assert matching.parse_score_response(content) is None


@pytest.mark.asyncio
async def test_client_can_be_constructed_with_declared_httpx_dependency():
    client = OpenAICompatClient()
    await client.aclose()


@pytest.fixture
def workflow_env(test_env, monkeypatch):
    session = test_env.database.session()
    svc = ModelConfigService(session)
    cfg = svc.create_config(
        name="offline fixture",
        provider="ollama",
        base_url=None,
        model_name="fixture",
        api_key=None,
    )
    svc.activate_config(cfg["config_id"], force=True)
    position = JobPosition(
        position_id="p1",
        platform_id="mock_platform",
        title="Python 数据开发",
        company="Fixture",
        city="长沙",
        salary_min=10000,
        salary_max=20000,
        industry="软件",
        experience_req="不限",
        publish_expire_at=datetime.now() + timedelta(days=30),
        fetched_at=datetime.now(),
    )

    class ScriptedClient:
        replies = []
        calls = []

        async def chat(self, **kwargs):
            self.calls.append(kwargs)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

    external = ScriptedClient()
    monkeypatch.setattr(matching, "get_llm_client", lambda: external)
    try:
        yield session, position, external
    finally:
        session.close()


RESUME = (
    "Python SQL 数据清洗、接口开发、模型实验及项目协作。" * 15
    + " 13800138000 user@example.com"
)


@pytest.mark.asyncio
async def test_repairs_once_saves_valid_score_and_trace_without_sensitive_text(
    workflow_env,
):
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    external.replies = [
        '{"score":101,"reason":"PRIVATE_MODEL_OUTPUT"}',
        '{"score":82,"reason":"数据处理经验匹配"}',
    ]
    result = await matching.AiMatchingService(session).score_one(
        "local_user", RESUME, position
    )
    assert result["status"] == "ok" and result["ai_score"] == 82
    run = session.get(AiMatchRunRow, result["run_id"])
    assert run.llm_calls == 2 and run.repair_count == 1 and run.failure_kind == ""
    stages = json.loads(run.stages_json)
    assert [s["node"] for s in stages] == [
        "gate",
        "context",
        "score",
        "validate",
        "repair",
        "validate",
        "save",
    ]
    assert all(s["duration_ms"] >= 0 for s in stages)
    assert "PRIVATE_MODEL_OUTPUT" not in run.stages_json
    assert "13800138000" not in json.dumps(external.calls, ensure_ascii=False)
    assert "user@example.com" not in json.dumps(external.calls, ensure_ascii=False)
    assert session.scalar(select(AiMatchResultRow.score)) == 82


@pytest.mark.asyncio
async def test_second_invalid_response_falls_back_without_cache_or_unbounded_retry(
    workflow_env,
):
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    external.replies = ["not json", "still not json"]
    result = await matching.AiMatchingService(session).score_one(
        "local_user", RESUME, position
    )
    assert result["status"] == "fallback" and result["ai_score"] is None
    run = session.get(AiMatchRunRow, result["run_id"])
    assert (
        run.failure_kind == "bad_format"
        and run.llm_calls == 2
        and run.repair_count == 1
    )
    assert session.scalar(select(AiMatchResultRow)) is None


@pytest.mark.asyncio
async def test_cache_hit_does_not_call_model_again(workflow_env):
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    external.replies = ['{"score":76,"reason":"技能匹配"}']
    svc = matching.AiMatchingService(session)
    await svc.score_one("local_user", RESUME, position)
    result = await svc.score_one("local_user", RESUME, position)
    run = session.get(AiMatchRunRow, result["run_id"])
    assert result["ai_score"] == 76 and run.cache_hit and run.llm_calls == 0
    assert len(external.calls) == 1


@pytest.mark.asyncio
async def test_transport_failure_is_classified_and_does_not_enter_format_repair(
    workflow_env,
):
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    external.replies = [LlmCallError(FailureKind.timeout, "超时")]
    result = await matching.AiMatchingService(session).score_one(
        "local_user", RESUME, position
    )
    run = session.get(AiMatchRunRow, result["run_id"])
    assert result["status"] == "fallback" and run.failure_kind == "timeout"
    assert run.llm_calls == 1 and run.repair_count == 0


@pytest.mark.asyncio
async def test_disabled_ai_and_short_input_never_call_model(workflow_env):
    from app.ai.ai_settings import AiSettings
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    svc = matching.AiMatchingService(session)
    short = await svc.score_one("local_user", "太短", position)
    assert (
        session.get(AiMatchRunRow, short["run_id"]).failure_kind == "input_insufficient"
    )
    AiSettings(session).set("ai_enabled", False)
    disabled = await svc.score_one("local_user", RESUME, position)
    assert session.get(AiMatchRunRow, disabled["run_id"]).failure_kind == "ai_disabled"
    assert external.calls == []


@pytest.mark.asyncio
async def test_unexpected_provider_error_is_isolated_without_exposing_exception(
    workflow_env,
):
    from app.ai.models import AiMatchRunRow

    session, position, external = workflow_env
    external.replies = [RuntimeError("PRIVATE_PROVIDER_ERROR")]
    result = await matching.AiMatchingService(session).score_one(
        "local_user", RESUME, position
    )
    assert result["status"] == "fallback" and "PRIVATE_PROVIDER_ERROR" not in str(
        result
    )
    run = session.get(AiMatchRunRow, result["run_id"])
    assert run.failure_kind == "internal_error"
    assert run.llm_calls == 1


@pytest.mark.asyncio
async def test_openai_client_classifies_empty_choices_as_format_error():
    import httpx

    client = OpenAICompatClient()
    await client._http.aclose()
    client._http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"choices": []})
        )
    )
    try:
        with pytest.raises(LlmCallError) as error:
            await client.chat(
                base_url="http://fixture/v1",
                model_name="fixture",
                api_key=None,
                messages=[{"role": "user", "content": "test"}],
                call_kind=matching.CallKind.match,
                provider="ollama",
            )
        assert error.value.kind == FailureKind.bad_format
    finally:
        await client.aclose()
