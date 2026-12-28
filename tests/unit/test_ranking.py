"""离线推荐回归，所有简历与职位均为合成样例。"""

from datetime import datetime

import pytest

from app.domain.models import JobIntention, JobPosition
from app.matching.engine import WeightedFactorEngine
from app.matching.evaluate import blind_sheet, evaluate
from app.matching.ranking import rank, rank_many
from app.parsers.resume_parser import DefaultResumeParser, ResumeRawText
from app.platforms.spi import PositionDTO


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    monkeypatch.delenv("RESUME_EMBEDDING_PATH", raising=False)


def profile(text):
    return DefaultResumeParser().build_profile(ResumeRawText(text, True))


def test_skill_boundaries_and_no_dilution():
    assert profile("JavaScript、MySQL、Django、GitHub、GUI").skills == {"javascript", "mysql", "django"}
    assert profile("精通Java、Go和C++，熟悉C#").skills == {"java", "go", "c++", "c#"}
    engine = WeightedFactorEngine()
    job = PositionDTO("a", "mock", "Java / Python", "A", "深圳")
    assert engine.compute_score(profile("JavaScript"), job).factors["skill"] == 0
    assert engine.compute_score(profile("Java SQL Docker"), job).factors["skill"] == 0.5


def job(jd=None, **overrides):
    now = datetime(2026, 1, 1)
    fields = dict(
        position_id="p", platform_id="mock", title="开发工程师", company="测试",
        city="深圳", salary_min=12000, salary_max=20000, industry="销售",
        experience_req="", publish_expire_at=now, fetched_at=now, jd_text=jd,
    )
    return JobPosition(**{**fields, **overrides})


def test_jd_weights_and_verbatim_evidence():
    person = profile("开发了 Python 服务。\n我没有 Docker 经验。")
    result = rank(person, job("必备：Python、SQL；加分项：Docker。待确认：Linux"), JobIntention())
    assert result["required"] == ["python", "sql"]
    assert result["preferred"] == ["docker"]
    assert any("linux" in item.lower() for item in result["unknown"])
    assert result["evidence"] == {"python": "开发了 Python 服务"}
    assert result["skill_coverage"] == pytest.approx(2/5)
    assert set(result["gaps"]) == {"sql", "docker"}
    assert all("Python" in item for item in result["suggestions"])


def test_jd_sections_and_aliases():
    result = rank(profile("使用可编程逻辑控制器和人机界面完成组态。"),
                  job("任职要求\n1. 掌握PLC、HMI\n2. 熟悉Modbus优先\n加分项\nSCADA\n伺服"),
                  JobIntention())
    assert set(result["required"]) == {"plc", "hmi"}
    assert set(result["preferred"]) == {"modbus", "scada", "伺服"}
    assert result["evidence"]["plc"] == "使用可编程逻辑控制器和人机界面完成组态"
    assert "电气" in profile("电气、EPLAN、AutoCAD、变频器").skills
    assert {"llm", "rag", "pytorch"} <= profile("大语言模型、RAG、PyTorch").skills


def test_unknowns_and_hard_constraints():
    person = profile("Python 3年经验")
    intention = JobIntention(city="深圳", salary_min=15000)
    missing = rank(person, job(title="Python", city="", salary_min=None, salary_max=None), intention)
    assert missing["insufficient"] and missing["coverage"] < 1 and not missing["constraints"]
    assert missing["score"] < 60 and any("JD" in field for field in missing["unknown"])
    assert "销售" not in missing["required"]  # 搜索行业不能作为要求
    low = job("熟悉Python", city="上海", salary_max=13000, experience_req="5年以上")
    reject = rank(person, low, intention)
    assert len(reject["constraints"]) == 3 and reject["score"] < 30
    accept = rank(person, job("熟悉Python", city="深圳市", experience_req="3-5年"), intention)
    assert accept["coverage"] == accept["skill_coverage"] == 1
    assert not accept["constraints"] and accept["score"] > reject["score"]


def test_batch_and_semantic_recall_without_false_evidence():
    person = profile("面向知识库的向量检索。")
    jobs = [job("RAG 工程实践"), job("需要PLC 自动化控制")]
    results = rank_many(person, jobs, JobIntention())
    assert results == [rank(person, p, JobIntention()) for p in jobs]
    assert results[0]["semantic"] > results[1]["semantic"]
    assert results[0]["score"] > results[1]["score"]
    assert not results[0]["evidence"] and results[0]["gaps"] == ["rag"]
    assert rank_many(person, [], JobIntention()) == []


def test_nonmatching_resume_details_never_reduce_default_score():
    position = job("要求熟悉Python，JavaScript优先。")
    minimal = rank(profile("Python"), position, JobIntention())
    extras = rank(profile("Python SQL Docker Linux"), position, JobIntention())
    assert minimal["score"] == extras["score"]
    assert extras["preferred"] == ["javascript"] and extras["required"] == ["python"]


def test_local_model_is_opt_in_offline_and_batched(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    calls = []

    class LocalModel:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def encode(self, texts, **kwargs):
            calls.append(texts)
            return [[1., 0.], [1., 0.], [0., 1.]]

    monkeypatch.setenv("RESUME_EMBEDDING_PATH", str(tmp_path))
    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=LocalModel))
    results = rank_many(profile("Python"), [job("RAG"), job("PLC")], JobIntention())
    assert calls[0] == (str(tmp_path), {"local_files_only": True, "trust_remote_code": False})
    assert len(calls) == 2 and len(calls[1]) == 3
    assert [r["semantic"] for r in results] == [1., 0.]
    monkeypatch.setenv("RESUME_EMBEDDING_PATH", str(tmp_path / "absent"))
    assert rank_many(profile("AI"), [job("PLC")], JobIntention())[0]["semantic_backend"] == "concepts-fallback"


def test_fixed_pool_blind_labels_top10_and_rerank():
    sheet = blind_sheet()
    assert len(sheet["positions"]) == 36
    assert all(row["label"] is None and "score" not in row for row in sheet["pairs"])
    with pytest.raises(ValueError):
        evaluate(labels=sheet)
    for row in sheet["pairs"]:
        row.update(label="待确认", score=43, cost_cny=0.01)
    results = evaluate(labels=sheet, predictions=sheet)
    assert len(results["groups"]) == 3
    for comparison in results["groups"].values():
        assert set(comparison) == {"legacy", "hybrid", "reranked"}
        assert comparison["reranked"]["cost_per_call_cny"] == 0.01
        assert comparison["reranked"]["calls"] == 36
        assert comparison["hybrid"]["hard_violations"] == 0
        assert comparison["legacy"]["citation_errors"] is None
        for report in comparison.values():
            assert len(report["top10"]) == 10
            assert report["willing"] == 0
    sheet["pairs"][0]["score"] = True
    with pytest.raises(ValueError):
        evaluate(predictions=sheet)
    sheet["pairs"].pop(0)
    with pytest.raises(ValueError):
        evaluate(labels=sheet)


def test_partial_information_cannot_confirm_conflicts():
    person = profile("2年经验，Python")
    intent = JobIntention(city="深圳", salary_min=15000)
    position = job("要求熟悉Python，待确认：驻场要求", city="广州/深圳",
                   experience_req="2–4年", salary_max=None, salary_min=12000)
    result = rank(person, position, intent)
    assert not result["constraints"] and result["coverage"] < 1.
    assert any("月薪" in item for item in result["unknown"])
    assert not any("经验要求" in item for item in result["unknown"])
    assert any("驻场" in item for item in result["unknown"])


def test_experience_in_jd_is_actionable_when_explicit():
    person = profile("2年经验，Python")
    conflict = rank(person, job("需Python，至少5年工作经验。"), JobIntention())
    assert any("经验" in item for item in conflict["constraints"])
    non_requirement = rank(person, job("产品运行5年以上。Python"), JobIntention())
    assert not non_requirement["constraints"]


def test_ambiguous_alternatives_and_unverified_requirements():
    person = profile("熟悉PLC。我不会Java。")
    result = rank(person, job("要求PLC。本科及以上。Python或Java任选其一。"), JobIntention())
    assert result["required"] == ["plc"] and not result["gaps"]
    assert any("本科" in x for x in result["unknown"])
    assert any("任选" in x for x in result["unknown"])
    assert result["coverage"] < 1.


def test_contact_info_does_not_become_skill_or_quote():
    person = profile("java@example.com 13800138000 开发 Python 服务。")
    result = rank(person, job("Python、Java"), JobIntention())
    assert result["evidence"] == {"python": "开发 Python 服务"}
    assert "java" not in person.skills
    assert "13800138000" not in str(result)
