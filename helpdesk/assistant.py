from typing import Optional

from .extractor import TriageExtractor
from .mock_services import MockDiagnosticService, MockTicketStore
from .policy import compute_priority, missing_required_slots
from .state import TriageSessionState


CONFIRM_WORDS = {"yes", "y", "confirm", "confirmed", "go ahead", "create it", "proceed"}
CANCEL_WORDS = {"no", "n", "cancel", "stop", "don't", "do not"}
CORRECTION_CUES = ("correction", "actually", "sorry,", "mistake", "instead", "not mac", "not windows", "didn't")


class HelpdeskTriageAssistant:
    def __init__(
        self,
        extractor: TriageExtractor,
        diagnostics: MockDiagnosticService,
        ticket_store: MockTicketStore,
    ):
        self.extractor = extractor
        self.diagnostics = diagnostics
        self.ticket_store = ticket_store

    def handle_turn(self, state: TriageSessionState, user_message: str) -> str:
        state.turn_count += 1
        msg = user_message.strip()
        lower = msg.lower()

        # 1. Handle pending ticket confirmation
        if state.awaiting_confirmation:
            if lower in CONFIRM_WORDS or any(lower.startswith(w + " ") for w in CONFIRM_WORDS):
                ticket = self.ticket_store.create_ticket(
                    session_id=state.session_id,
                    device_details=state.device_details or "Unspecified device",
                    symptoms=state.symptoms or "Unspecified issue",
                    tried_fixes=state.tried_fixes,
                    diagnostic_results=state.diagnostic_results,
                    priority=state.priority or "P3",
                )
                state.awaiting_confirmation = False
                state.created_ticket_id = ticket["ticket_id"]
                state.history.append({"role": "user", "content": msg})
                reply = (
                    f"Ticket **{ticket['ticket_id']}** created.\n"
                    f"- Priority: **{ticket['priority']}**\n"
                    f"- Device: {ticket['device_details']}\n"
                    f"- Symptoms: {ticket['symptoms']}\n"
                    f"- Fixes Already Tried: {', '.join(ticket['tried_fixes']) if ticket['tried_fixes'] else 'None'}"
                )
                state.history.append({"role": "assistant", "content": reply})
                return reply

            if lower in CANCEL_WORDS:
                state.awaiting_confirmation = False
                state.history.append({"role": "user", "content": msg})
                reply = "Okay, I have not created a ticket. Let me know what you would like to update or fix."
                state.history.append({"role": "assistant", "content": reply})
                return reply

        # 2. Extract slots & apply corrections
        is_correction = any(cue in lower for cue in CORRECTION_CUES)
        extracted = self.extractor.extract(state, msg)
        changed_fields = state.apply_extraction(extracted, is_correction=is_correction)
        state.history.append({"role": "user", "content": msg})

        if state.scope == "out_of_scope":
            reply = (
                "I can only help with IT helpdesk issues, diagnostics, and support tickets "
                "(not HR/leave, payroll, or facilities requests). Let me know if you have an IT issue."
            )
            state.history.append({"role": "assistant", "content": reply})
            return reply

        # 3. Ask targeted follow-up if required details are missing
        missing = missing_required_slots(state)
        if missing:
            reply = f"Got it. Before I run diagnostics, could you share: {', '.join(missing)}?"
            state.history.append({"role": "assistant", "content": reply})
            return reply

        # 4. Run or refresh mock diagnostics if not yet run or invalidated by a correction
        if not state.diagnostic_results or state.diagnostics_stale:
            state.diagnostic_results = self.diagnostics.run_diagnostics(
                device_details=state.device_details,
                symptoms=state.symptoms,
                tried_fixes=state.tried_fixes,
            )
            state.diagnostics_stale = False

        # 5. Compute priority & present confirmation summary before creating ticket
        state.priority = compute_priority(state)
        state.awaiting_confirmation = True

        diag_lines = []
        for d in state.diagnostic_results:
            if d.get("status") == "error":
                diag_lines.append(f"- Diagnostic error: {d.get('error')}")
            else:
                line = f"- {d.get('check')}: {d.get('detail')}"
                if d.get("recommended_step"):
                    line += f" (Next step: {d['recommended_step']})"
                diag_lines.append(line)

        correction_note = (
            f"Updated fields from your message: {', '.join(changed_fields)}.\n\n"
            if is_correction and changed_fields
            else ""
        )
        tried_str = ", ".join(state.tried_fixes) if state.tried_fixes else "None"

        reply = (
            f"{correction_note}"
            f"Please confirm if you'd like me to raise a ticket with these details:\n"
            f"- **Device:** {state.device_details}\n"
            f"- **Symptoms:** {state.symptoms}\n"
            f"- **Tried Fixes:** {tried_str}\n"
            f"- **Diagnostics:**\n" + "\n".join(diag_lines) + "\n"
            f"- **Proposed Priority:** {state.priority}\n\n"
            "Reply **yes** to create the ticket or share any changes."
        )
        state.history.append({"role": "assistant", "content": reply})
        return reply