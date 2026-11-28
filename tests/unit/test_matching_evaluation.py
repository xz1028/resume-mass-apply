import json
import os
import subprocess
import sys

import pytest


def test_evaluation_separates_invalid_outputs_and_score_band_agreement():
    from app.ai.matching.evaluate import evaluate_predictions

    cases = [
        {"id": "a", "score_range": [70, 100]},
        {"id": "b", "score_range": [0, 30]},
        {"id": "c", "score_range": [40, 70]},
        {"id": "d", "score_range": [0, 100]},
    ]
    report = evaluate_predictions(
        cases,
        {
            "a": '{"score":85,"reason":"匹配"}',
            "b": '{"score":90,"reason":"不符合参考区间"}',
            "c": "not json",
        },
        mode="predictions",
    )
    assert report["schema_valid_rate"] == 0.5
    assert report["score_band_agreement"] == 0.25
    assert report["failures"] == {
        "bad_format": 1,
        "missing_prediction": 1,
        "score_outside_reference": 1,
    }
    assert report["quality_claim_allowed"] is False


@pytest.mark.parametrize("console_encoding", ["utf-8", "cp1252"])
def test_replay_cli_produces_report_and_identifies_fixture_mode(
    tmp_path, console_encoding
):
    target = tmp_path / "report.json"
    run = subprocess.run(
        [sys.executable, "-m", "app.ai.matching.evaluate", "--output", str(target)],
        capture_output=True,
        text=True,
        encoding="ascii",
        env={**os.environ, "PYTHONIOENCODING": console_encoding + ":strict"},
    )
    assert run.returncode == 0, run.stderr
    report = json.loads(target.read_text(encoding="utf-8"))
    assert json.loads(run.stdout) == report
    assert report["mode"] == "fixture_replay" and report["total"] == 12
    assert report["schema_valid_rate"] < 1
    assert report["quality_claim_allowed"] is False
