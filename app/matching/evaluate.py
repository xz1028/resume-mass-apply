"""固定候选池的 Top 10 检索评测。不会访问网络或调用外部评分服务。"""

import argparse
import json
import math
from pathlib import Path

from app.matching.benchmark import HARD_CONFLICTS, INTENT, JOBS, PROFILES, sample_label
from app.matching.engine import WeightedFactorEngine
from app.matching.ranking import rank_many
from app.parsers.resume_parser import (
    LEGACY_VOCABULARY, DefaultResumeParser, ResumeMatchProfile, ResumeRawText, extract_skills,
)


class _Legacy(WeightedFactorEngine):
    """冻结 c5f15d7 的技能分母和子串命中行为，仅用于对照。"""

    @staticmethod
    def _skill_factor(resume, position):
        text = " ".join([position.title, position.experience_req, position.industry]).lower()
        return sum(s in text for s in resume.skills) / (len(resume.skills) or 1)


def blind_sheet() -> dict:
    return {
        "profiles": PROFILES.copy(),
        "intention": INTENT.to_dict(),
        "positions": [
            {field: getattr(p, field) for field in (
                "position_id", "title", "city", "experience_req", "salary_min", "salary_max", "jd_text"
            )} for p in JOBS
        ],
        "pairs": [{"direction": d, "id": p.position_id, "label": None}
                  for d in PROFILES for p in JOBS],
    }


def _validate(sheet: dict, field: str) -> dict:
    source = blind_sheet()
    if any(sheet.get(k) != source[k] for k in ("profiles", "intention", "positions")):
        raise ValueError("简历、意向或岗位池与当前版本不一致")
    expected = {(r["direction"], r["id"]) for r in source["pairs"]}
    indexed = {}
    for row in sheet["pairs"]:
        key = (row["direction"], row["id"])
        if key in indexed or key not in expected:
            raise ValueError(f"重复或多余的评分组合 {key}")
        value = row.get(field)
        if field == "score":
            cost = row.get("cost_cny")
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError(f"{key} 需要 0–100 的整数评分")
            if cost is not None and (type(cost) not in (int, float) or cost < 0 or not math.isfinite(cost)):
                raise ValueError(f"{key} 的单次费用无效")
        elif value not in ("愿意投", "待确认", "不投"):
            raise ValueError(f"{key} 未标注或标签无效")
        indexed[key] = row
    if expected != indexed.keys():
        raise ValueError("未覆盖全部方向和岗位")
    return indexed


def _report(order, labels, citations=None, costs=None):
    top = order[:10]
    quotes, errors = 0, 0
    if citations:
        text, evidence = citations
        for key in top:
            for skill, quote in evidence[key].items():
                quotes += 1
                errors += int(quote not in text or skill not in extract_skills(quote))
    return {
        "top10": top,
        "willing": sum(labels[key] == "愿意投" for key in top),
        "pending": sum(labels[key] == "待确认" for key in top),
        "hard_violations": len(set(top) & HARD_CONFLICTS),
        "citations": quotes,
        "citation_errors": errors if citations else None,
        "calls": len(costs or []),
        "cost_per_call_cny": (round(sum(costs) / len(costs), 8)
                              if costs and None not in costs else None),
    }


def evaluate(labels: dict | None = None, predictions: dict | None = None) -> dict:
    human = _validate(labels, "label") if labels is not None else None
    external = _validate(predictions, "score") if predictions is not None else None
    groups = {}
    ids = [p.position_id for p in JOBS]
    legacy = _Legacy(intention=INTENT)
    weights = {"skill": 0.5, "experience": 0.2, "city": 0.15, "salary": 0.15}
    for direction, text in PROFILES.items():
        choices = {k: human[direction, k]["label"] if human else sample_label(direction, k)
                   for k in ids}
        profile = DefaultResumeParser().build_profile(ResumeRawText(text, True))
        old = ResumeMatchProfile(text, {s for s in LEGACY_VOCABULARY if s in text.lower()},
                                 profile.years_of_experience)
        old_scores = {p.position_id: legacy.compute_score(old, p).value for p in JOBS}
        rows = rank_many(profile, JOBS, INTENT, weights=weights)
        ranks = dict(zip(ids, rows, strict=True))
        evidence = (text, {k: v["evidence"] for k, v in ranks.items()})
        groups[direction] = {
            "legacy": _report(sorted(ids, key=lambda k: -old_scores[k]), choices),
            "hybrid": _report(sorted(ids, key=lambda k: (
                bool(ranks[k]["constraints"]), -ranks[k]["score"])), choices, evidence),
        }
        if external:
            order = sorted(ids, key=lambda k: (
                bool(ranks[k]["constraints"]), -external[direction, k]["score"], -ranks[k]["score"]))
            costs = [external[direction, k].get("cost_cny") for k in ids]
            groups[direction]["reranked"] = _report(order, choices, evidence, costs)
    return {"positions": len(ids), "labels": "provided" if human else "synthetic",
            "backend": rows[0]["semantic_backend"], "groups": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blind", type=Path, help="导出未标注样本并退出")
    parser.add_argument("--labels", type=Path, help="盲标结果 JSON")
    parser.add_argument("--predictions", type=Path, help="模型预先打分的 JSON")
    args = parser.parse_args()
    if args.blind:
        args.blind.parent.mkdir(parents=True, exist_ok=True)
        with args.blind.open("x", encoding="utf-8") as file:
            json.dump(blind_sheet(), file, ensure_ascii=False, indent=2)
        return
    report = evaluate(*[json.loads(path.read_text(encoding="utf-8")) if path else None
                        for path in (args.labels, args.predictions)])
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
