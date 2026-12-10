from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class TriageSessionState:
    session_id: str
    turn_count: int = 0
    scope: str = "unknown"  # "in_scope" | "out_of_scope" | "ambiguous" | "unknown"
    device_details: Optional[str] = None
    symptoms: Optional[str] = None
    tried_fixes: List[str] = field(default_factory=list)
    diagnostic_results: List[Dict[str, Any]] = field(default_factory=list)
    diagnostics_stale: bool = False
    priority: Optional[str] = None  # "P1" | "P2" | "P3" | "P4" | None
    reasoning: Optional[str] = None
    awaiting_confirmation: bool = False
    created_ticket_id: Optional[str] = None
    history: List[Dict[str, str]] = field(default_factory=list)

    def add_tried_fixes(self, fixes: List[str]) -> None:
        existing_lower = {f.lower().strip() for f in self.tried_fixes}
        for fix in fixes:
            cleaned = fix.strip()
            if not cleaned or cleaned.lower() in {"none", "n/a", "na"}:
                continue
            if cleaned.lower() not in existing_lower:
                self.tried_fixes.append(cleaned)
                existing_lower.add(cleaned.lower())

    def apply_extraction(self, extracted: Dict[str, Any], is_correction: bool = False) -> List[str]:
        changed: List[str] = []

        new_scope = (extracted.get("scope") or "").strip().lower()
        if new_scope in {"in_scope", "out_of_scope", "ambiguous"} and new_scope != self.scope:
            self.scope = new_scope
            changed.append("scope")

        new_device = (extracted.get("device_details") or "").strip()
        if new_device and new_device.upper() not in {"N/A", "NONE", "UNKNOWN"}:
            if is_correction or not self.device_details or new_device.lower() != self.device_details.lower():
                self.device_details = new_device
                self.diagnostics_stale = bool(self.diagnostic_results)
                changed.append("device_details")

        new_symptoms = (extracted.get("symptoms") or "").strip()
        if new_symptoms and new_symptoms.upper() not in {"N/A", "NONE", "UNKNOWN"}:
            if is_correction or not self.symptoms or new_symptoms.lower() != self.symptoms.lower():
                self.symptoms = new_symptoms
                self.diagnostics_stale = bool(self.diagnostic_results)
                changed.append("symptoms")

        raw_fixes = extracted.get("tried_fixes") or []
        if isinstance(raw_fixes, str):
            parsed_fixes = [x.strip() for x in raw_fixes.split(",") if x.strip()]
        elif isinstance(raw_fixes, list):
            parsed_fixes = [str(x).strip() for x in raw_fixes if str(x).strip()]
        else:
            parsed_fixes = []

        if parsed_fixes:
            before_len = len(self.tried_fixes)
            self.add_tried_fixes(parsed_fixes)
            if len(self.tried_fixes) > before_len:
                changed.append("tried_fixes")

        new_priority = (extracted.get("priority") or "").strip().upper()
        if new_priority in {"P1", "P2", "P3", "P4"} and new_priority != self.priority:
            self.priority = new_priority
            changed.append("priority")

        if extracted.get("reasoning"):
            self.reasoning = str(extracted["reasoning"]).strip()

        if changed:
            self.awaiting_confirmation = False

        return changed