"""Response generation: template-based, built only from values in the state and tool results.

Templates (not an LLM) are used for replies so the assistant can never invent a
ticket ID, a diagnostic reading or a priority that the code did not produce.
"""
from __future__ import annotations

from .state import DiagnosticResult, TriageState

STATUS_TAG = {"ok": "OK", "issue_found": "ISSUE", "error": "FAILED"}

GREETING = ("Hi! I'm the IT helpdesk triage assistant. Tell me what's going wrong "
            "(device, app, what you see) and anything you've already tried.")
ASK_ISSUE = "Could you describe the IT problem - which device or app, and what is happening?"
EMPTY_INPUT = "I didn't receive any text. Please describe the IT problem you're facing."

QUESTIONS = {
    "os": "Which operating system is the device running - Windows 10/11, macOS or Linux? (An asset tag such as LT-1001 also works.)",
    "location": "Which floor are you on? (for example: 'floor 3')",
}


def out_of_scope(topic: str | None) -> str:
    where = {"HR": "the HR portal or your HR partner", "Facilities": "the Facilities desk"}.get(topic or "", "the right team")
    what = f"That looks like a {topic} question" if topic else "That doesn't look like an IT problem"
    return (f"{what}, so I can't help with it or look it up - please contact {where}. "
            "I handle IT issues (devices, network/VPN, email, apps, printers) and raise IT tickets. "
            "Is there an IT problem I can help with?")


def diag_line(r: DiagnosticResult) -> str:
    code = f" [{r.error_code}]" if r.error_code else ""
    return f"  - {r.check}: {STATUS_TAG.get(r.status, r.status)}{code} - {r.detail}"


def device_choice(candidates: list[dict]) -> str:
    lines = ["You have more than one registered device. Which one has the problem?"]
    for i, c in enumerate(candidates, 1):
        lines.append(f"  {i}. {c['asset_tag']} - {c['model']} ({c['os']} {c['os_version']})")
    return "\n".join(lines)


def summary(state: TriageState, label: str, suggestion: str | None) -> str:
    lines = ["Here is what I have (please review):",
             f"  Issue:        {state.symptom or label}",
             f"  Category:     {label}",
             f"  Device:       {state.device.label()}"]
    if state.location:
        lines.append(f"  Location:     {state.location}")
    lines.append(f"  Already tried: {', '.join(state.tried_fixes) if state.tried_fixes else 'nothing reported'}")
    lines.append("  Diagnostics:")
    lines.extend(diag_line(r) for r in state.diagnostics)
    if any(r.status == "error" for r in state.diagnostics):
        lines.append("  (A failed check means I have NO reading for it - the engineer will re-run it.)")
    lines.append(f"  Priority:     {state.priority} - {'; '.join(state.priority_reasons)}")
    if suggestion:
        lines.append(f"Something you haven't tried yet: {suggestion}.")
        lines.append("Reply 'yes' to raise the ticket now, 'tried that' if you already did it, "
                     "'no' to cancel, or tell me what to change.")
    else:
        lines.append("There are no more self-help steps I can suggest for this. "
                     "Reply 'yes' to raise the ticket, 'no' to cancel, or tell me what to change.")
    return "\n".join(lines)


def ticket_created(ticket: dict) -> str:
    return (f"Done - ticket {ticket['ticket_id']} has been created (status: {ticket['status']}, "
            f"priority {ticket['priority']}).\n"
            f"  Summary: {ticket['summary']}\n"
            f"  Device: {ticket['device']} | Tried: {', '.join(ticket['tried_fixes']) or 'none'}\n"
            "You can ask me for its status any time using the ticket ID.")


def ticket_status(ticket: dict) -> str:
    return (f"Ticket {ticket['ticket_id']}: status '{ticket['status']}', priority {ticket['priority']}, "
            f"created {ticket['created_at']} - {ticket['summary']}")
