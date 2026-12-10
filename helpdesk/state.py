"""Dialogue state for one helpdesk conversation."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import nlu


@dataclass
class TriageSessionState:
    session_id: str
    turn_count: int = 0
    scope: str = "unknown"  # "in_scope" | "out_of_scope" | "ambiguous" | "unknown"

    # --- device ---
    os: Optional[str] = None
    device_type: Optional[str] = None
    device_model: Optional[str] = None
    asset: Optional[Dict[str, Any]] = None  # record returned by the asset lookup
    employee_id: Optional[str] = None
    pending_choice: List[Dict[str, Any]] = field(default_factory=list)  # ambiguous asset candidates
    unsupported_os: Optional[str] = None

    # --- issue ---
    symptoms: Optional[str] = None
    category: Optional[str] = None
    location: Optional[str] = None
    deadline: bool = False
    org_wide: bool = False
    impact_note: Optional[str] = None

    # --- memory of fixes ---
    tried_fixes: List[str] = field(default_factory=list)  # human readable
    tried_fix_ids: List[str] = field(default_factory=list)  # canonical ids

    # --- backend results ---
    diagnostic_results: List[Dict[str, Any]] = field(default_factory=list)
    diagnostics_signature: Optional[Tuple] = None
    priority: Optional[str] = None
    priority_reason: Optional[str] = None

    # --- flow control ---
    awaiting_confirmation: bool = False
    created_ticket_id: Optional[str] = None
    ticket_error: Optional[str] = None

    # --- bookkeeping / observability ---
    history: List[Dict[str, str]] = field(default_factory=list)
    history_start: int = 0  # index of the first transcript entry that belongs to the current issue
    last_events: List[str] = field(default_factory=list)
    extractor_mode: str = "n/a"

    # ------------------------------------------------------------------ #
    @property
    def device_details(self) -> Optional[str]:
        return nlu.describe_device(self.device_model, self.device_type, self.os)

    def start_new_issue(self) -> None:
        """Forget everything about the previous (finished) issue but keep session + transcript."""
        fresh = TriageSessionState(session_id=self.session_id)
        keep = {"session_id": self.session_id, "turn_count": self.turn_count, "history": self.history, "history_start": len(self.history)}
        for name, value in vars(fresh).items():
            setattr(self, name, keep.get(name, value))

    def add_tried_fix(self, fix_id: Optional[str], label: str) -> bool:
        label = label.strip()
        if not label or label.lower() in {"none", "n/a", "na", "no"}:
            return False
        if fix_id:
            if fix_id in self.tried_fix_ids:
                return False
            self.tried_fix_ids.append(fix_id)
        elif label.lower() in {f.lower() for f in self.tried_fixes}:
            return False
        self.tried_fixes.append(label)
        return True

    def _forget_old_platform(self, old_os: str) -> None:
        """A correction changed the OS family: drop facts that were derived from the old platform."""
        self.device_model = None
        self.asset = None
        if self.symptoms:
            old = {"macOS": r"mac(?:\s?os|book(?:\s+(?:pro|air))?)?", "Windows": r"windows(?:\s*\d+)?", "Linux": r"linux|ubuntu",
                   "iOS": r"ios|iphone|ipad", "Android": r"android"}.get(nlu.family(old_os) or "", r"$^")
            cleaned = re.sub(rf"\s+(?:on|in|using)\s+(?:my|the|a|an)?\s*(?:{old})\b", "", self.symptoms, flags=re.I)
            cleaned = re.sub(rf"\b(my|the|a|an)\s+(?:{old})\b(?!\s+(?:laptop|pc|computer|machine|device|phone|tablet|desktop))", r"\1 device", cleaned, flags=re.I)
            self.symptoms = re.sub(r"\s+([.,;!?])", r"\1", cleaned).strip()

    # ------------------------------------------------------------------ #
    def apply_extraction(self, ext: Dict[str, Any]) -> List[str]:
        """Merge a normalised extraction into the state. Returns human-readable change notes."""
        changes: List[str] = []

        # operating system (latest explicit mention wins; never downgrade 'Windows 11' -> 'Windows')
        new_os = ext.get("os")
        if new_os and new_os != self.os:
            if not (self.os and nlu.family(new_os) == nlu.family(self.os) and " " not in new_os):
                changes.append(f"OS: {self.os} -> {new_os}" if self.os else f"OS: {new_os}")
                if self.os and nlu.family(new_os) != nlu.family(self.os):
                    self._forget_old_platform(self.os)
                self.os = new_os
        self.unsupported_os = ext.get("unsupported_os") or None

        new_type, new_model = ext.get("device_type"), ext.get("device_model")
        if new_model and new_model != self.device_model:
            changes.append(f"device: {new_model}")
            self.device_model = new_model
            if new_type:
                self.device_type = new_type
        elif new_type and new_type != self.device_type and new_type != "computer":
            changes.append(f"device type: {new_type}")
            self.device_type = new_type

        # symptoms / category
        new_cat, new_symptoms = ext.get("category"), ext.get("symptoms")
        if new_symptoms:
            if not self.symptoms:
                self.symptoms = new_symptoms
                changes.append("issue captured")
            elif new_cat and new_cat != "other" and new_cat != self.category and ext.get("has_symptom_cue"):
                self.symptoms = new_symptoms
                changes.append("issue updated")
        if new_cat and new_cat != "other" and new_cat != self.category:
            self.category = new_cat
        elif new_cat and not self.category:
            self.category = new_cat

        if ext.get("location") and ext["location"] != self.location:
            self.location = ext["location"]
            changes.append(f"location: {self.location}")

        # urgency / impact (explicit retractions are honoured: "not urgent")
        for key, label in (("deadline", "deadline pressure"), ("org_wide", "wide impact")):
            value = ext.get("signals", {}).get(key)
            if value is not None and value != getattr(self, key):
                setattr(self, key, value)
                changes.append(f"{label}: {'yes' if value else 'no'}")
        if ext.get("impact_note"):
            self.impact_note = ext["impact_note"]

        # fixes already tried
        for fix_id, label in ext.get("fixes", []):
            if self.add_tried_fix(fix_id, label):
                changes.append(f"tried fix added: {label}")

        if changes:
            self.awaiting_confirmation = False
        return changes
