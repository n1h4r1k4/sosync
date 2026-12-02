import json
import sys

from evals import run_eval
from sosync import config


def test_eval_scores_the_baselines(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run_eval", "--seeds", "1,2", "--strategies", "desk,rules,oracle"])
    run_eval.main()
    report = json.loads((config.EVAL_RESULTS_DIR / "latest.json").read_text())
    by = {s["strategy"]: s for s in report["summary"]}
    assert set(by) == {"desk", "rules", "oracle"}
    assert by["oracle"]["critical_safe_pct"] >= by["desk"]["critical_safe_pct"]
    assert by["oracle"]["wasted_trips"] <= by["desk"]["wasted_trips"]
    assert "| Metric" in (config.EVAL_RESULTS_DIR / "latest.md").read_text()
