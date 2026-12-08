"""Dialogue manager: the per-turn pipeline and the triage state machine.

handle(session_id, text):
  1. preprocess input             (nlu.preprocess)
  2. understand it                (extractor.parse -> NLUResult)
  3. route dialogue acts          (reset / ticket status / out of scope / confirm / deny ...)
  4. update state + corrections   (_apply: overwrite slots, invalidate dependent results)
  5. validate / ask for missing   (policy.missing_slots, asset registry lookups)
  6. act through mock services    (diagnostics, then ticket only after explicit 'yes')
  7. generate the reply           (responses.* templates, from state values only)

Stages: COLLECTING -> [AWAITING_DEVICE_CHOICE] -> AWAITING_CONFIRMATION -> CLOSED
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import responses as R
from .nlu import NLUResult, RuleExtractor, preprocess
from .policy import TriagePolicy
from .services import ServiceError, Services
from .state import Stage, TriageState

log = logging.getLogger("helpdesk")


@dataclass
class Reply:
    text: str
    state: TriageState


class DialogueManager:
    def __init__(self, services: Services, extractor=None, session_dir: Optional[Path] = None):
        self.services = services
        self.policy = TriagePolicy(services.rules, services.fixes)
        self.extractor = extractor or RuleExtractor(services.rules)
        self.sessions: dict[str, TriageState] = {}
        self.session_dir = session_dir  # optional: save a JSON snapshot of each session per turn

    # ------------------------------------------------------------ public API
    def start_session(self, employee_id: Optional[str] = None, session_id: Optional[str] = None) -> TriageState:
        state = TriageState(employee_id=employee_id.upper() if employee_id else None)
        if session_id:
            state.session_id = session_id
        self.sessions[state.session_id] = state
        return state

    def handle(self, session_id: str, raw_text: str) -> Reply:
        state = self.sessions.get(session_id) or self.start_session(session_id=session_id)
        text = preprocess(raw_text)
        state.turn_count += 1
        state.history.append({"role": "user", "text": text})
        try:
            reply = self._turn(state, text)
        except Exception:  # last-resort guard: never crash the chat, never claim an action
            log.exception("unexpected error in turn")
            reply = ("Sorry - something went wrong on my side while processing that. "
                     "Nothing was changed or submitted. Please try again.")
        state = self.sessions[session_id]  # _turn may have replaced it (new issue / reset)
        state.history.append({"role": "bot", "text": reply})
        self._persist(state)
        return Reply(reply, state)

    # ------------------------------------------------------------ one turn
    def _turn(self, state: TriageState, text: str) -> str:
        if not text:
            return R.EMPTY_INPUT
        nlu = self.extractor.parse(text, state)
        log.debug("NLU(%s): %s", nlu.source, nlu)

        if nlu.reset:
            self.sessions[state.session_id] = state.new_issue()
            return "OK, starting over. " + R.ASK_ISSUE

        if nlu.ticket_ref and not nlu.category:
            return self._ticket_status(nlu.ticket_ref)

        if state.stage == Stage.CLOSED:
            if nlu.category:  # a new problem after the previous one was closed
                state = state.new_issue()
                self.sessions[state.session_id] = state
            else:
                done = f"ticket {state.ticket_id} is raised" if state.ticket_id else "your last issue is closed"
                return f"Your {done}. Describe a new IT problem, or ask for a ticket's status (e.g. 'status of INC-1001')."

        if nlu.out_of_scope and not nlu.category:
            return R.out_of_scope(nlu.oos_topic)  # state untouched, nothing looked up

        parts: list[str] = []

        if state.stage == Stage.AWAITING_DEVICE_CHOICE:
            if not self._resolve_device_choice(state, text, nlu, parts):
                return "Sorry, I couldn't tell which device you mean.\n" + R.device_choice(state.device_candidates)

        changes = self._apply(state, nlu, parts)

        if nlu.tried_that and state.suggested_fix_id:
            fix_text = self.policy.fix_text(state.issue_category, state.suggested_fix_id)
            state.tried_fix_ids.append(state.suggested_fix_id)
            state.tried_fixes.append(fix_text or state.suggested_fix_id)
            parts.append(f"Noted - you've already tried: {fix_text}.")
            changes.append("tried_fixes")

        if nlu.resolved and not changes:
            state.stage = Stage.CLOSED
            return "Great, glad it's working now. I haven't raised a ticket. Come back any time."

        if state.stage == Stage.AWAITING_CONFIRMATION and not changes:
            if nlu.confirm:
                return self._create_ticket(state)
            if nlu.deny:
                state.stage = Stage.COLLECTING
                return "OK - I have NOT raised a ticket. Tell me what to change, or say 'start over'."
            return "Please reply 'yes' to raise the ticket, 'no' to cancel, or tell me what to change."

        if not state.issue_category:
            if nlu.greeting and not changes:
                return R.GREETING
            parts.append(R.ASK_ISSUE)
            return "\n".join(parts)

        return self._evaluate(state, parts)

    # ------------------------------------------------------------ state update
    def _apply(self, state: TriageState, nlu: NLUResult, parts: list[str]) -> list[str]:
        """Merge NLU slots into the state. Returns names of fields that changed."""
        changes: list[str] = []
        dev = state.device

        if nlu.category and (not state.issue_category or (nlu.correction_cue and nlu.category != state.issue_category)):
            if state.issue_category:
                parts.append(f"Updated issue type: {self.policy.category_label(state.issue_category)} -> "
                             f"{self.policy.category_label(nlu.category)}.")
            state.issue_category, state.symptom = nlu.category, nlu.symptom
            state.diagnostics_stale = True
            changes.append("issue_category")

        if nlu.asset_tag and nlu.asset_tag != dev.asset_tag:
            try:
                asset = self.services.assets.lookup(nlu.asset_tag)
                self._use_asset(state, asset)
                parts.append(f"Found {asset['asset_tag']} in the asset registry: {state.device.label()}.")
                changes.append("device")
            except ServiceError as err:
                parts.append(f"I couldn't find asset {nlu.asset_tag} in the asset registry ({err.code}). "
                             "Please check the tag on the sticker, or just tell me the OS.")

        if nlu.unsupported_os:
            parts.append(f"Note: {nlu.unsupported_os} is not a supported operating system here "
                         f"(supported: {', '.join(self.services.rules['supported_os'])}).")

        if nlu.os and (nlu.os != dev.os or (nlu.os_version and nlu.os_version != dev.os_version)):
            if dev.os and nlu.os != dev.os:
                parts.append(f"Updated operating system: {dev.os} -> {nlu.os}.")
                if not nlu.model:  # old model/asset belonged to the old OS
                    dev.model, dev.asset_tag = None, None
            dev.os, dev.os_version = nlu.os, nlu.os_version
            state.diagnostics_stale = True
            changes.append("os")
        if nlu.model and nlu.model != dev.model:
            dev.model = nlu.model
            changes.append("model")
        if nlu.device_type and not dev.device_type:
            dev.device_type = nlu.device_type

        if nlu.location and nlu.location != state.location:
            if state.location:
                parts.append(f"Updated location: {state.location} -> {nlu.location}.")
            state.location = nlu.location
            state.diagnostics_stale = True
            changes.append("location")

        if nlu.urgency_high is not None and nlu.urgency_high != state.urgency_high:
            state.urgency_high, state.urgency_reason = nlu.urgency_high, nlu.urgency_reason
            changes.append("urgency")
        if nlu.impact and nlu.impact != state.impact:
            state.impact, state.impact_reason = nlu.impact, nlu.impact_reason
            changes.append("impact")
        if nlu.multi_user and not state.multi_user:
            state.multi_user = True
            changes.append("multi_user")

        new_fixes = [f for f in nlu.tried_fixes if f.lower() not in (t.lower() for t in state.tried_fixes)]
        if new_fixes:
            state.tried_fixes.extend(new_fixes)
            parts.append(f"Noted - you've already tried: {', '.join(new_fixes)}.")
            changes.append("tried_fixes")
        return changes

    def _use_asset(self, state: TriageState, asset: dict) -> None:
        old_os = state.device.os
        state.device.asset_tag = asset["asset_tag"]
        state.device.model = asset["model"]
        state.device.device_type = asset["device_type"]
        state.device.os = asset["os"]
        state.device.os_version = asset["os_version"]
        if old_os != asset["os"]:
            state.diagnostics_stale = True

    def _resolve_device_choice(self, state: TriageState, text: str, nlu: NLUResult, parts: list[str]) -> bool:
        cands = state.device_candidates
        low = text.lower()
        picked = None
        ordinals = {"1": 0, "first": 0, "one": 0, "2": 1, "second": 1, "two": 1, "3": 2, "third": 2}
        for c in cands:
            if nlu.asset_tag and c["asset_tag"] == nlu.asset_tag:
                picked = c
        if not picked:
            scored = []
            for c in cands:
                words = {c["asset_tag"].lower(), c["os"].lower(), *c["model"].lower().split()}
                if c["os"] == "macOS":
                    words |= {"mac", "macbook", "apple"}
                score = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", low))
                scored.append((score, c))
            best = max(s for s, _ in scored)
            top = [c for s, c in scored if s == best]
            if best > 0 and len(top) == 1:
                picked = top[0]
        if not picked:
            m = re.search(r"\b(1|2|3|first|second|third|one|two)\b", low)
            if m and ordinals[m.group(1)] < len(cands):
                picked = cands[ordinals[m.group(1)]]
        if not picked:
            return False
        self._use_asset(state, picked)
        state.device_candidates = []
        state.stage = Stage.COLLECTING
        nlu.os = nlu.os_version = nlu.model = nlu.asset_tag = None  # already applied from the registry
        parts.append(f"Got it - {state.device.label()}.")
        return True

    # ------------------------------------------------------------ validate, act, summarise
    def _evaluate(self, state: TriageState, parts: list[str]) -> str:
        missing = self.policy.missing_slots(state)

        if "os" in missing and state.employee_id:
            try:
                assets = self.services.assets.assets_for_employee(state.employee_id)
            except ServiceError:
                assets = []
            if len(assets) == 1:
                self._use_asset(state, assets[0])
                parts.append(f"Using your registered device {state.device.label()} - tell me if that's wrong.")
                missing.remove("os")
            elif len(assets) > 1:
                state.device_candidates = assets
                state.stage = Stage.AWAITING_DEVICE_CHOICE
                parts.append(R.device_choice(assets))
                return "\n".join(parts)

        if missing:
            state.stage = Stage.COLLECTING
            parts.append(R.QUESTIONS[missing[0]])
            return "\n".join(parts)

        if state.diagnostics_stale:
            rerun = bool(state.diagnostics)
            state.diagnostics = [self.services.diagnostics.run(c, state.device.os, state.location)
                                 for c in self.policy.checks_for(state)]
            state.diagnostics_stale = False
            if rerun:
                parts.append("I re-ran the diagnostics for the updated details.")

        # fix memory: map the user's own words to known fixes, then pick an untried one
        for text in state.tried_fixes:
            for fid in self.policy.match_fix_ids(state.issue_category, text):
                if fid not in state.tried_fix_ids:
                    state.tried_fix_ids.append(fid)
        fix = self.policy.next_fix(state)
        state.suggested_fix_id = fix["id"] if fix else None

        previous = state.priority
        state.priority, state.priority_reasons = self.policy.compute_priority(state)
        if previous and previous != state.priority:
            parts.append(f"Priority changed from {previous} to {state.priority}.")

        state.stage = Stage.AWAITING_CONFIRMATION
        parts.append(R.summary(state, self.policy.category_label(state.issue_category), fix["text"] if fix else None))
        return "\n".join(parts)

    def _create_ticket(self, state: TriageState) -> str:
        payload = {
            "summary": state.symptom,
            "category": state.issue_category,
            "priority": state.priority,
            "priority_reasons": state.priority_reasons,
            "employee_id": state.employee_id,
            "device": state.device.label(),
            "location": state.location,
            "tried_fixes": list(state.tried_fixes),
            "diagnostics": [vars(d) for d in state.diagnostics],
        }
        key = f"{state.session_id}:{state.issue_category}:{state.symptom}"  # same issue -> same ticket
        try:
            created = self.services.tickets.create(payload, idempotency_key=key)
            ticket = self.services.tickets.get(created["ticket_id"])  # read back: report what was really stored
        except ServiceError as err:
            return (f"I couldn't create the ticket - the ticket service returned {err.code}. "
                    "No ticket has been raised. Reply 'yes' to try again, or 'no' to cancel.")
        state.ticket_id = ticket["ticket_id"]
        state.stage = Stage.CLOSED
        return R.ticket_created(ticket)

    def _ticket_status(self, ticket_id: str) -> str:
        try:
            return R.ticket_status(self.services.tickets.get(ticket_id))
        except ServiceError:
            return f"I couldn't find a ticket with ID {ticket_id}. Please check the number (format INC-1234)."

    def _persist(self, state: TriageState) -> None:
        if not self.session_dir:
            return
        self.session_dir.mkdir(parents=True, exist_ok=True)
        with open(self.session_dir / f"{state.session_id}.json", "w", encoding="utf-8") as fh:
            json.dump(state.to_dict(), fh, indent=2)
