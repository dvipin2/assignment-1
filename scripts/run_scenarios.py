"""Run every scenario in scenarios/scenarios.json, write transcripts and a results table.

  python scripts/run_scenarios.py            # writes transcripts/UC-xx.md + transcripts/RESULTS.md
Exit code is non-zero if any expectation fails.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.dialogue import DialogueManager  # noqa: E402
from helpdesk.services import Services  # noqa: E402


def get_path(state: dict, dotted: str):
    cur = state
    for part in dotted.split("."):
        cur = cur.get(part) if isinstance(cur, dict) else None
    return cur


def check_turn(reply_text: str, state: dict, expect: dict) -> list[str]:
    """Return a list of failed expectations (empty list = pass)."""
    fails = []
    for s in expect.get("contains", []):
        if s not in reply_text:
            fails.append(f"reply should contain {s!r}")
    for s in expect.get("not_contains", []):
        if s in reply_text:
            fails.append(f"reply should NOT contain {s!r}")
    for key, want in expect.get("state", {}).items():
        got = get_path(state, key)
        if want == "@notnull":
            ok = got is not None
        elif isinstance(want, list):
            ok = isinstance(got, list) and all(w in got for w in want)
        else:
            ok = got == want
        if not ok:
            fails.append(f"state.{key} = {got!r}, expected {want!r}")
    return fails


def run_scenario(sc: dict, ticket_file: Path) -> tuple[list[dict], bool]:
    services = Services(ticket_file=ticket_file, faults=set(sc.get("faults", [])))
    dm = DialogueManager(services)
    state = dm.start_session(employee_id=sc.get("employee"))
    rows, all_ok = [], True
    for turn in sc["turns"]:
        reply = dm.handle(state.session_id, turn["user"])
        fails = check_turn(reply.text, reply.state.to_dict(), turn.get("expect", {}))
        all_ok &= not fails
        rows.append({"user": turn["user"], "bot": reply.text, "fails": fails,
                     "stage": reply.state.stage.value, "priority": reply.state.priority})
    return rows, all_ok


def main() -> int:
    scenarios = json.loads((ROOT / "scenarios" / "scenarios.json").read_text(encoding="utf-8"))
    out = ROOT / "transcripts"
    out.mkdir(exist_ok=True)
    summary = ["# Scenario results", "", "| ID | Scenario | Turns | Result | Failed checks |", "|---|---|---|---|---|"]
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for sc in scenarios:
            rows, ok = run_scenario(sc, Path(tmp) / f"{sc['id']}.json")
            failed += not ok
            lines = [f"# {sc['id']} - {sc['title']}", ""]
            if sc.get("employee"):
                lines += [f"_Signed-in synthetic employee: {sc['employee']}_", ""]
            for i, r in enumerate(rows, 1):
                lines += [f"**Turn {i} - User:** {r['user']}", "", "**Assistant:**", "```", r["bot"], "```",
                          f"_stage: {r['stage']}, priority: {r['priority']}_ - "
                          + ("expectations PASS" if not r["fails"] else "FAIL: " + "; ".join(r["fails"])), ""]
            (out / f"{sc['id']}.md").write_text("\n".join(lines), encoding="utf-8")
            fails = "; ".join(f for r in rows for f in r["fails"]) or "-"
            summary.append(f"| {sc['id']} | {sc['title']} | {len(rows)} | {'PASS' if ok else 'FAIL'} | {fails} |")
            print(f"{sc['id']}: {'PASS' if ok else 'FAIL'}")
    (out / "RESULTS.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
