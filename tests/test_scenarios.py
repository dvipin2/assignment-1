"""The 7 end-to-end use cases from scenarios/scenarios.json (same data as the transcripts)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from run_scenarios import run_scenario  # noqa: E402

SCENARIOS = json.loads((ROOT / "scenarios" / "scenarios.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenario(scenario, tmp_path):
    rows, ok = run_scenario(scenario, tmp_path / "tickets.json")
    failures = [f"turn {i}: {f}" for i, r in enumerate(rows, 1) for f in r["fails"]]
    assert ok, "\n".join(failures)
