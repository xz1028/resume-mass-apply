"""Synthetic matching evaluation: replay by default; external model calls require --live."""

import argparse
import asyncio
from collections import Counter
import json
import os
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

from app.ai.matching.service import parse_score_response


def evaluate_predictions(cases: list[dict], predictions: dict, *, mode: str) -> dict:
    details = []
    failures = Counter()
    valid = agreement = 0
    for case in cases:
        raw = predictions.get(case["id"])
        parsed = parse_score_response(raw) if isinstance(raw, str) else None
        score = parsed[0] if parsed else None
        if raw is None:
            failure = "missing_prediction"
        elif parsed is None:
            failure = "bad_format"
        else:
            valid += 1
            if case["score_range"][0] <= score <= case["score_range"][1]:
                agreement += 1
                failure = ""
            else:
                failure = "score_outside_reference"
        if failure:
            failures[failure] += 1
        details.append(
            {
                "id": case["id"],
                "score": score,
                "reference_range": case["score_range"],
                "failure": failure,
            }
        )
    total = len(cases)
    return {
        "mode": mode,
        "total": total,
        "schema_valid_rate": round(valid / total, 4) if total else None,
        "score_band_agreement": round(agreement / total, 4) if total else None,
        "failures": dict(failures),
        "cases": details,
        "quality_claim_allowed": False,
        "limitation": "合成样例的人工设计区间仅用于回归与诊断；回放结果不是实际模型能力，在线结果也不代表真实招聘效果。",
    }


async def live_predictions(cases, base_url, model):
    from app.ai.llm.client import LlmCallError, OpenAICompatClient
    from app.ai.models import CallKind
    from app.ai.privacy import mask_text
    from app.ai.prompts import build_match_messages

    client = OpenAICompatClient()
    privacy = SimpleNamespace(
        mask_enabled=True, mask_fields=["phone", "email"], send_full_resume=False
    )
    predictions = {}
    try:
        for case in cases:
            try:
                predictions[case["id"]] = await client.chat(
                    base_url=base_url,
                    model_name=model,
                    api_key=os.environ.get("RMA_EVAL_API_KEY"),
                    provider="openai_compat",
                    messages=build_match_messages(
                        mask_text(case["jd"], privacy),
                        mask_text(case["resume"], privacy),
                    ),
                    call_kind=CallKind.match,
                )
            except LlmCallError:
                # No response: counted as missing_prediction; no exception text or input is printed.
                pass
    finally:
        await client.aclose()
    return predictions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases",
        type=Path,
        default=None,
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--predictions",
        type=Path,
        help="JSON object mapping case id to raw model response",
    )
    source.add_argument(
        "--live",
        action="store_true",
        help="Explicitly call the specified model; may incur fees",
    )
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(
        args.cases.read_text(encoding="utf-8")
        if args.cases
        else files("app.ai.matching")
        .joinpath("eval_cases.json")
        .read_text(encoding="utf-8")
    )
    if not cases or len({c["id"] for c in cases}) != len(cases):
        parser.error("评测样例必须非空，且id不能重复")
    if args.live:
        if not args.base_url or not args.model:
            parser.error("--live需要--base-url和--model")
        predictions = asyncio.run(live_predictions(cases, args.base_url, args.model))
        mode = "live_model"
    elif args.predictions:
        predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
        mode = "predictions"
    else:
        predictions = {c["id"]: c["replay_response"] for c in cases}
        mode = "fixture_replay"
    report = evaluate_predictions(cases, predictions, mode=mode)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    # Keep redirected stdout valid on legacy Windows code pages; the report file
    # retains readable UTF-8 Chinese. Both decode to the same JSON object.
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
