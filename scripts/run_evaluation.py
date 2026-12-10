"""Reproducible evaluation + transcript generator.

    python scripts/run_evaluation.py                 # offline rules, 3 repeats
    python scripts/run_evaluation.py --llm --repeats 3   # same, with the Ollama extractor

Writes docs/transcripts.md and docs/EVALUATION.md (overwritten on every run).
"""
import argparse
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk import nlu  # noqa: E402
from helpdesk.extractor import parse_with_rules  # noqa: E402
from helpdesk.factory import build_assistant  # noqa: E402
from helpdesk.state import TriageSessionState  # noqa: E402

SCENARIOS = [
    {"id": "UC-01", "name": "Multi-turn slot filling + fix memory", "fail": None,
     "msgs": ["Hi, my corporate VPN keeps disconnecting every 10 minutes.", "It's a Windows 11 laptop, and I already restarted the VPN app.", "yes"],
     "check": lambda c: c.state.os == "Windows 11" and c.state.tried_fix_ids == ["restart_vpn_app"] and len(c.tickets) == 1},
    {"id": "UC-02", "name": "Many details in one message", "fail": None,
     "msgs": ["Urgent—my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset.", "yes"],
     "check": lambda c: c.state.priority == "P1" and c.state.tried_fix_ids == ["power_hold", "smc_reset"] and len(c.tickets) == 1},
    {"id": "UC-03", "name": "User correction (OS) + new fix", "fail": None,
     "msgs": ["Outlook crashes when opening shared calendars on my Mac.", "Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache.", "yes"],
     "check": lambda c: c.state.os == "Windows" and "clear_outlook_cache" in c.state.tried_fix_ids and c.tickets[0]["diagnostic_results"][0]["check"] == "windows_outlook_profile_diag"},
    {"id": "UC-04", "name": "Diagnostic service error + retry", "fail": "diag",
     "msgs": ["My laptop Wi-Fi keeps dropping on floor 3. My asset tag is LT-1042.", "retry", "yes"],
     "check": lambda c: len(c.tickets) == 1 and all(d["status"] != "error" for d in c.tickets[0]["diagnostic_results"])},
    {"id": "UC-05", "name": "Out-of-scope request", "fail": None,
     "msgs": ["Can you check how many sick leaves I have left next week?"],
     "check": lambda c: c.state.symptoms is None and len(c.tickets) == 0},
    {"id": "EX-06", "name": "Ambiguous employee devices", "fail": None,
     "msgs": ["My device is very slow, my employee id is EMP-1002", "the second one", "yes"],
     "check": lambda c: len(c.tickets) == 1 and c.tickets[0]["asset_tag"] == "PH-3001"},
    {"id": "EX-07", "name": "Unknown asset tag then manual details", "fail": None,
     "msgs": ["My VPN drops, asset tag LT-9999", "It's a MacBook Air", "yes"],
     "check": lambda c: len(c.tickets) == 1 and c.tickets[0]["asset_tag"] is None and c.tickets[0]["os"] == "macOS"},
    {"id": "EX-08", "name": "Ticket write failure then retry", "fail": "write",
     "msgs": ["My Windows 10 laptop is very slow", "yes", "yes"],
     "check": lambda c: len(c.tickets) == 1},
]

# (utterance, expected os, expected category, expected fix ids)
LABELLED = [
    ("My corporate VPN keeps disconnecting every 10 minutes.", None, "vpn", []),
    ("It's a Windows 11 laptop, and I already restarted the VPN app.", "Windows 11", "vpn", ["restart_vpn_app"]),
    ("Urgent—my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset.", "macOS", "boot", ["power_hold", "smc_reset"]),
    ("Outlook crashes when opening shared calendars on my Mac.", "macOS", "email", []),
    ("Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache.", "Windows", "email", ["clear_outlook_cache"]),
    ("My laptop Wi-Fi keeps dropping on floor 3.", None, "network", []),
    ("Excel keeps freezing on my Windows 10 desktop, I rebooted twice.", "Windows 10", "crash", ["reboot_device"]),
    ("The office printer is jammed again, I power cycled the printer.", None, "printer", ["restart_printer"]),
    ("My Ubuntu ThinkPad is really slow since the update.", "Linux", "slow", []),
    ("iPhone can't connect to the corporate network, I toggled Wi-Fi off and on.", "iOS", "network", ["toggle_wifi"]),
    ("My Windows laptop is getting restarted after 5 mins automatically", "Windows", "boot", []),
    ("Should I restart the VPN app?", None, "vpn", []),
    ("I haven't tried reinstalling Teams yet, it crashes on my Mac", "macOS", "crash", []),
    ("Android phone, Outlook email not syncing, cleared the cache", "Android", "email", ["clear_cache"]),
    ("Everyone on floor 2 has no internet", None, "network", []),
    ("Laptop screen is black screen and fans spinning, Linux", "Linux", "boot", []),
]


class Chat:
    def __init__(self, use_llm, fail):
        self.assistant = build_assistant(use_llm=use_llm, ticket_path=tempfile.mkdtemp() + "/tickets.json")
        if fail == "diag":
            self.assistant.diagnostics.arm_failure()
        if fail == "write":
            self.assistant.ticket_store.arm_write_failure()
        self.state = TriageSessionState(session_id="eval")
        self.log = []
        self.gate_violations = 0
        self.bad_ids = 0

    @property
    def tickets(self):
        return self.assistant.ticket_store.list_tickets()

    def say(self, msg):
        before, was_awaiting = len(self.tickets), self.state.awaiting_confirmation
        reply = self.assistant.handle_turn(self.state, msg)
        if len(self.tickets) > before and not (was_awaiting and nlu.classify_reply(msg) == "confirm"):
            self.gate_violations += 1
        known = {t["ticket_id"] for t in self.tickets}
        self.bad_ids += sum(1 for t in nlu._TICKET_RE.findall(reply) if t.upper() not in known)
        self.log.append((msg, reply))
        return reply


def run_once(use_llm):
    out = {"scenario_pass": 0, "gate_violations": 0, "bad_ids": 0, "fix_repeats": 0, "transcripts": []}
    for sc in SCENARIOS:
        c = Chat(use_llm, sc["fail"])
        for m in sc["msgs"]:
            c.say(m)
        ok = bool(sc["check"](c))
        out["scenario_pass"] += ok
        out["gate_violations"] += c.gate_violations
        out["bad_ids"] += c.bad_ids
        # a recommended 'Suggested next step' must never match a tried fix
        for _, reply in c.log:
            if "Suggested next step:" in reply:
                step = reply.split("Suggested next step:")[1].splitlines()[0].lower()
                for fid in c.state.tried_fix_ids:
                    if nlu.FIX_LABELS[fid].lower().split()[0] in step and nlu.FIX_LABELS[fid].lower().split()[-1] in step:
                        out["fix_repeats"] += 1
        out["transcripts"].append((sc, ok, c.log))
    state = TriageSessionState(session_id="lab")
    ex = build_assistant(use_llm=use_llm).extractor
    hits = {"os": 0, "category": 0, "fixes": 0}
    for text, os_, cat, fixes in LABELLED:
        e = ex.extract(TriageSessionState(session_id="lab"), text) if use_llm else parse_with_rules(text)
        hits["os"] += e["os"] == os_
        hits["category"] += e["category"] == cat
        hits["fixes"] += sorted(f for f, _ in e["fixes"] if f) == sorted(fixes)
    out["slots"] = hits
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--repeats", type=int, default=3)
    args = ap.parse_args()

    runs, t0 = [], time.time()
    for _ in range(args.repeats):
        runs.append(run_once(args.llm))
    elapsed = time.time() - t0
    n_sc, n_lab = len(SCENARIOS), len(LABELLED)

    def avg(key):
        return sum(r[key] for r in runs) / len(runs)

    def slot(key):
        return sum(r["slots"][key] for r in runs) / len(runs)

    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)

    t = ["# Conversation transcripts (generated by `scripts/run_evaluation.py`)\n",
         f"Extractor: {'LLM' if args.llm else 'offline rules'} · transcripts below are from repeat 1 of {args.repeats}. Data is synthetic.\n"]
    for sc, ok, log in runs[0]["transcripts"]:
        t.append(f"\n## {sc['id']} - {sc['name']}  ({'PASS' if ok else 'FAIL'})\n")
        if sc["fail"]:
            t.append(f"_Fault injected: {'diagnostic timeout' if sc['fail'] == 'diag' else 'ticket write error'}_\n")
        for u, a in log:
            t.append(f"**User:** {u}\n\n**Assistant:**\n\n" + "\n".join("> " + ln for ln in a.splitlines()) + "\n")
    (docs / "transcripts.md").write_text("\n".join(t), encoding="utf-8")

    try:
        import streamlit, pytest  # noqa
        versions = f"streamlit {streamlit.__version__}, pytest {pytest.__version__}"
    except Exception:
        versions = "n/a"
    rows = [
        ("Scenario pass rate", f"{avg('scenario_pass'):.1f} / {n_sc}", "End-to-end: every use case reaches its success condition"),
        ("Slot accuracy - OS", f"{slot('os'):.1f} / {n_lab}", "Extraction validated against labelled utterances"),
        ("Slot accuracy - issue category", f"{slot('category'):.1f} / {n_lab}", ""),
        ("Slot accuracy - tried fixes (exact set)", f"{slot('fixes'):.1f} / {n_lab}", "Includes negated/question/symptom look-alikes"),
        ("Fix-repeat violations", f"{avg('fix_repeats'):.0f}", "Target 0: a tried fix is never suggested again"),
        ("Confirmation-gate violations", f"{avg('gate_violations'):.0f}", "Target 0: tickets only written after an explicit yes"),
        ("Invented ticket IDs in replies", f"{avg('bad_ids'):.0f}", "Target 0: every ID shown exists in the store"),
    ]
    md = ["# Evaluation results (generated)\n",
          "| Metric | Result (mean of repeats) | Why it matters |", "|---|---|---|"]
    md += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    md += ["\n## Reproducibility\n",
           f"- Command: `python scripts/run_evaluation.py{' --llm' if args.llm else ''} --repeats {args.repeats}`",
           f"- Extractor: {'Ollama LLM (see .env: HELPDESK_LLM_MODEL, temperature 0.0, JSON mode)' if args.llm else 'offline rule-based extractor (deterministic, no model)'}",
           f"- Repeats: {args.repeats} (wall time {elapsed:.1f}s) · scenarios: {n_sc} · labelled utterances: {n_lab}",
           f"- Python {platform.python_version()} on {platform.system()} {platform.release()}; {versions}",
           "- Batch size: n/a (one message per turn). Quantisation: n/a offline; for Ollama it is whatever the pulled tag ships (record `ollama show <model>` output in the report)."]
    (docs / "EVALUATION.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
