"""Response generation. All user-facing text is template based, so the assistant can only
state facts that came from the dialogue state or from a mock service result."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .state import TriageSessionState

OUT_OF_SCOPE = (
    "I can only help with IT helpdesk issues (devices, VPN, network, email/software problems) and IT tickets. "
    "I can't help with HR, leave, payroll or facilities requests, and I haven't looked anything up or created a ticket. "
    "If you have an IT problem, tell me what's happening."
)

MODEL_UNAVAILABLE = (
    "I couldn't reach the language model that reads your message, so I haven't changed anything or created a ticket. "
    "Please make sure the model service is running (for Ollama: `ollama serve`) and send your message again."
)

GREETING_ASK = "Hi! I'm the IT helpdesk triage assistant. What issue are you seeing, and on which device (e.g. 'Windows 11 laptop')?"

QUESTIONS = {
    "issue": "What problem are you seeing? Please describe what happens (and any error message or deadline).",
    "device": "Which device and operating system is this on (for example 'Windows 11 laptop', 'MacBook Pro', 'Ubuntu ThinkPad')?",
    "os": "Which operating system is it running (Windows 10/11, macOS, Linux, iOS or Android)?",
}


def ask_for_missing(missing: List[str], notes: List[str]) -> str:
    lead = ("\n".join(notes) + "\n\n") if notes else "Got it. "
    if missing == ["issue"] or "issue" in missing and len(missing) == 1:
        return lead + QUESTIONS["issue"]
    if "issue" in missing:
        return lead + QUESTIONS["issue"] + " " + QUESTIONS[missing[1]]
    return lead + QUESTIONS[missing[0]]


def unsupported_os(name: str) -> str:
    return (
        f"{name} is not a supported platform for the IT helpdesk (supported: Windows 10/11, macOS, Linux, iOS, Android). "
        "If you're on a supported device, tell me which one; otherwise this needs to go through the legacy-systems team."
    )


def choice_prompt(candidates: List[Dict[str, Any]], employee_id: str) -> str:
    lines = [f"{i}. {c['model']} ({c['type']}, {c['os']}) - asset {c['asset_tag']}" for i, c in enumerate(candidates, 1)]
    return f"I found {len(candidates)} devices registered to {employee_id}:\n" + "\n".join(lines) + "\nWhich one is affected? (reply with the number or the device name)"


def _diag_lines(results: List[Dict[str, Any]]) -> List[str]:
    lines = []
    for r in results:
        if r.get("status") == "error":
            lines.append(f"  - {r['check']}: FAILED - {r.get('error')}")
        else:
            lines.append(f"  - {r['check']} [{r['status']}]: {r.get('detail')}")
    return lines


def summary(
    state: TriageSessionState,
    changes: List[str],
    notes: List[str],
    next_step: Optional[str],
    skipped: List[str],
    rechecked: bool,
    show_changes: bool = True,
) -> str:
    parts: List[str] = []
    if notes:
        parts.append("\n".join(notes))
    if show_changes and changes:
        shown = [c for c in changes if c != "issue captured"]
        if shown:
            extra = " I re-ran the diagnostics and re-checked the priority." if rechecked else ""
            parts.append(f"Updated from your message: {'; '.join(shown)}.{extra}")

    failed = any(r.get("status") == "error" for r in state.diagnostic_results)
    diag = "\n".join(_diag_lines(state.diagnostic_results))
    lines = [
        "Here's what I have - please review:",
        f"- Device: {state.device_details or 'not specified'}" + (f" (asset {state.asset['asset_tag']})" if state.asset else ""),
        f"- Issue: {state.symptoms}",
    ]
    if state.location:
        lines.append(f"- Location: {state.location}")
    lines.append(f"- Fixes already tried: {', '.join(state.tried_fixes) if state.tried_fixes else 'none reported'}")
    lines.append("- Diagnostics (simulated):\n" + diag)
    if failed:
        lines.append(
            "  I won't guess results for the failed check. Reply 'retry' to run it again, or confirm to raise the ticket "
            "with the diagnostics recorded as unavailable."
        )
    if next_step:
        lines.append(f"- Suggested next step: {next_step}")
    if skipped:
        lines.append(f"- Not suggesting (you already tried): {', '.join(skipped)}")
    lines.append(f"- Proposed priority: {state.priority} - {state.priority_reason}")
    lines.append("\nShall I raise a ticket with these details? Reply 'yes' to confirm, or tell me what to change.")
    parts.append("\n".join(lines))
    return "\n\n".join(parts)


def ticket_created(ticket: Dict[str, Any]) -> str:
    tried = ", ".join(ticket["tried_fixes"]) if ticket["tried_fixes"] else "none reported"
    diag_note = "recorded as UNAVAILABLE (service error)" if any(d["status"] == "error" for d in ticket["diagnostic_results"]) else "attached"
    return (
        f"Ticket {ticket['ticket_id']} has been created (status {ticket['status']}, created {ticket['created_at']}).\n"
        f"- Priority: {ticket['priority']} - {ticket['priority_reason']}\n"
        f"- Device: {ticket['device_details']}\n"
        f"- Issue: {ticket['symptoms']}\n"
        f"- Fixes already tried: {tried}\n"
        f"- Diagnostics: {diag_note}\n"
        "Is there anything else I can help with? (Describe a new issue any time.)"
    )


def ticket_write_failed(error: str) -> str:
    return (
        f"I could NOT create the ticket: {error}\n"
        "No ticket exists yet. Reply 'yes' to try again, or tell me what to change."
    )


def ticket_status(ticket: Dict[str, Any]) -> str:
    return (
        f"Ticket {ticket['ticket_id']}: status {ticket['status']}, priority {ticket['priority']}, "
        f"created {ticket['created_at']}.\nIssue: {ticket['symptoms']} (device: {ticket['device_details']})"
    )
