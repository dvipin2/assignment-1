"""Dialogue manager: turns one user message into one assistant reply.

Per-turn pipeline (see ARCH.md for the diagram)
    ticket-status lookup -> post-ticket handling -> confirmation gate -> LLM extraction + validation
    -> scope check -> asset lookup / disambiguation -> state update (+corrections)
    -> validation -> missing-slot questions -> diagnostics -> priority -> summary + confirmation.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import nlu, responses
from .extractor import ExtractorUnavailable, TriageExtractor
from .mock_services import (
    AssetServiceUnavailable,
    MockAssetService,
    MockDiagnosticService,
    MockServiceError,
    MockTicketStore,
    TicketWriteError,
)
from .policy import compute_priority, missing_required_slots, recommend_next_step
from .state import TriageSessionState


class HelpdeskTriageAssistant:
    def __init__(
        self,
        extractor: TriageExtractor,
        diagnostics: MockDiagnosticService,
        ticket_store: MockTicketStore,
        assets: Optional[MockAssetService] = None,
    ):
        self.extractor = extractor
        self.diagnostics = diagnostics
        self.ticket_store = ticket_store
        self.assets = assets or MockAssetService()

    # ------------------------------------------------------------------ #
    def handle_turn(self, state: TriageSessionState, user_message: str) -> str:
        state.turn_count += 1
        state.last_events = []
        msg = (user_message or "").strip()
        try:
            reply = self._route(state, msg)
        except Exception as exc:  # last-resort guard: never crash, never claim an action
            state.last_events.append(f"internal_error: {type(exc).__name__}: {exc}")
            reply = (
                "Sorry, something went wrong on my side while handling that. No ticket was created. "
                "Please rephrase or try again."
            )
        state.history.append({"role": "user", "content": msg})
        state.history.append({"role": "assistant", "content": reply})
        return reply

    # ------------------------------------------------------------------ #
    def _route(self, state: TriageSessionState, msg: str) -> str:
        if not msg:
            return "I didn't receive a message. " + responses.GREETING_ASK

        # 1. Lookup of an existing ticket (second mock lookup; may find nothing)
        ticket_id = nlu.find_ticket_id(msg)
        if ticket_id:
            record = self.ticket_store.get_ticket(ticket_id)
            state.last_events.append(f"ticket_lookup {ticket_id}: {'found' if record else 'no match'}")
            if record:
                return responses.ticket_status(record)
            return f"I couldn't find any ticket with ID {ticket_id}. Please check the ID - I won't guess a status."

        reply_kind = nlu.classify_reply(msg)

        # 2. Conversation already ended in a ticket
        if state.created_ticket_id:
            if nlu.is_thanks(msg):
                return "You're welcome! Reach out any time you have another IT issue."
            if reply_kind == "confirm":
                return f"Ticket {state.created_ticket_id} was already created - nothing else is pending."
            if reply_kind == "cancel":
                return "Okay, nothing further from my side."
            if nlu.is_ticket_followup(msg):
                record = self.ticket_store.get_ticket(state.created_ticket_id)
                state.last_events.append(f"ticket_followup {state.created_ticket_id}")
                status = record["status"] if record else "OPEN"
                return (f"Ticket {state.created_ticket_id} is {status} with priority {state.priority}. "
                        "I can't give a resolution time - the IT support team picks tickets up in priority order and will contact you. "
                        "You can ask me for the status any time by quoting the ticket ID.")
            state.start_new_issue()
            state.last_events.append("new_issue_started")

        # 3. Confirmation gate (the only place a ticket is ever written)
        was_awaiting = state.awaiting_confirmation
        if was_awaiting:
            if reply_kind == "confirm":
                return self._create_ticket(state)
            if reply_kind == "cancel":
                state.awaiting_confirmation = False
                return "Okay, I have not created a ticket. Tell me what you'd like to change, or describe another issue."
        if reply_kind == "retry" and any(d.get("status") == "error" for d in state.diagnostic_results):
            state.diagnostic_results = self._run_diagnostics(state)
            state.last_events.append("diagnostics_retried")
            return self._finish(state, [], ["I re-ran the diagnostics."], rechecked=True)

        # 4. Extract (LLM or rules) and check scope
        try:
            ext = self.extractor.extract(state, msg)
        except ExtractorUnavailable as exc:
            state.extractor_mode = "unavailable"
            state.last_events.append(f"extractor_error={exc}")
            return responses.MODEL_UNAVAILABLE
        state.extractor_mode = ext["mode"]
        state.last_events.append(f"extractor={ext['mode']}")
        state.scope = ext["scope"]
        if ext["scope"] == "out_of_scope":
            note = "\n\n(Your ticket summary above is still waiting for confirmation.)" if was_awaiting else ""
            return responses.OUT_OF_SCOPE + note

        # 5. Asset lookup / disambiguation (mock lookup service)
        notes: List[str] = []
        self._resolve_assets(state, ext, msg, notes)

        # 6. Apply to state (handles corrections: latest value wins, dependants are re-checked below)
        prior_filled = bool(state.symptoms or state.os)
        changes = state.apply_extraction(ext)
        if changes:
            state.last_events.append("state_changes=" + "; ".join(changes))

        # 7. Validate
        if state.unsupported_os:
            return responses.unsupported_os(state.unsupported_os)
        if state.pending_choice:
            if not any("devices registered" in n for n in notes):
                notes.append(responses.choice_prompt(state.pending_choice, state.employee_id or "this employee"))
            return "\n\n".join(notes)

        # 8. Ask for what is still missing
        missing = missing_required_slots(state)
        if missing:
            return responses.ask_for_missing(missing, notes)

        # 9. Nothing changed while a summary was pending -> do not spam the summary again
        if was_awaiting and not changes and not notes:
            state.awaiting_confirmation = True
            return "I didn't catch a change. Reply 'yes' to raise the ticket as summarised above, or tell me what to update."

        return self._finish(state, changes, notes, show_changes=prior_filled)

    # ------------------------------------------------------------------ #
    def _resolve_assets(self, state: TriageSessionState, ext: Dict[str, Any], msg: str, notes: List[str]) -> None:
        def adopt(rec: Dict[str, Any]) -> None:
            state.asset = rec
            state.pending_choice = []
            state.employee_id = rec.get("employee_id")
            ext["os"] = ext.get("os") or rec["os"]
            ext["device_model"] = rec["model"]
            ext["device_type"] = rec["type"]
            ext["location"] = ext.get("location") or rec.get("location")
            notes.append(f"Found asset {rec['asset_tag']}: {rec['model']} ({rec['os']}).")

        try:
            if state.pending_choice:
                pick = nlu.resolve_choice(msg, state.pending_choice)
                if pick:
                    adopt(pick)
                    return
            tag, emp = ext.get("asset_tag"), ext.get("employee_id")
            if tag:
                rec = self.assets.by_asset_tag(tag)
                if rec:
                    adopt(rec)
                else:
                    state.asset = None
                    state.last_events.append(f"asset_lookup {tag}: no match")
                    notes.append(
                        f"I couldn't find asset tag {tag} in the asset registry. Please double-check the tag "
                        "(it's on the device sticker) or tell me the device and OS directly."
                    )
            elif emp:
                recs = self.assets.by_employee(emp)
                wanted = ext.get("device_type")
                narrowed = [r for r in recs if wanted and r["type"] == wanted] or recs
                state.employee_id = emp
                if not recs:
                    notes.append(f"No devices are registered to {emp}. Please tell me the device and OS directly.")
                elif len(narrowed) == 1:
                    adopt(narrowed[0])
                else:
                    state.pending_choice = narrowed
                    state.last_events.append(f"asset_lookup {emp}: ambiguous ({len(narrowed)})")
                    notes.append(responses.choice_prompt(narrowed, emp))
        except AssetServiceUnavailable as exc:
            state.last_events.append(f"asset_service_error={exc}")
            notes.append(f"The asset registry is unavailable ({exc}) so I can't look the device up. Please tell me the device and OS directly.")

    def _run_diagnostics(self, state: TriageSessionState) -> List[Dict[str, Any]]:
        try:
            return self.diagnostics.run_diagnostics(state.category or "other", state.os)
        except MockServiceError as exc:
            return [{"check": "diagnostic_service", "status": "error", "error": str(exc)}]

    def _finish(
        self, state: TriageSessionState, changes: List[str], notes: List[str], rechecked: bool = False, show_changes: bool = True
    ) -> str:
        signature = (state.category or "other", state.os)
        if not state.diagnostic_results or state.diagnostics_signature != signature:
            rechecked = rechecked or bool(state.diagnostic_results)
            state.diagnostic_results = self._run_diagnostics(state)
            state.diagnostics_signature = signature
            state.last_events.append("diagnostics_run=" + ",".join(f"{d['check']}:{d['status']}" for d in state.diagnostic_results))

        state.priority, state.priority_reason = compute_priority(state)
        next_step, skipped = recommend_next_step(state)
        state.awaiting_confirmation = True
        return responses.summary(state, changes, notes, next_step, skipped, rechecked, show_changes)

    def _create_ticket(self, state: TriageSessionState) -> str:
        try:
            ticket = self.ticket_store.create_ticket(
                session_id=state.session_id,
                priority=state.priority,
                priority_reason=state.priority_reason,
                device_details=state.device_details,
                os=state.os,
                category=state.category,
                symptoms=state.symptoms,
                location=state.location,
                asset_tag=state.asset["asset_tag"] if state.asset else None,
                impact_note=state.impact_note,
                tried_fixes=list(state.tried_fixes),
                diagnostic_results=list(state.diagnostic_results),
            )
        except TicketWriteError as exc:
            state.ticket_error = str(exc)
            state.last_events.append(f"ticket_write_error={exc}")
            return responses.ticket_write_failed(str(exc))  # still awaiting confirmation: user can retry
        state.ticket_error = None
        state.awaiting_confirmation = False
        state.created_ticket_id = ticket["ticket_id"]
        state.last_events.append(f"ticket_created={ticket['ticket_id']}")
        return responses.ticket_created(ticket)
