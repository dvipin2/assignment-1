from .state import TriageSessionState


def compute_priority(state: TriageSessionState) -> str:
    if state.priority in {"P1", "P2", "P3", "P4"}:
        return state.priority

    combined = f"{state.symptoms or ''} {state.device_details or ''}".lower()
    if any(k in combined for k in ["won't boot", "cannot boot", "demo", "outage", "down", "critical"]):
        return "P1"
    if any(k in combined for k in ["vpn", "crash", "cannot connect", "locked"]):
        return "P2"
    if any(k in combined for k in ["wi-fi", "wifi", "printer", "slow", "freeze"]):
        return "P3"
    return "P4"


def missing_required_slots(state: TriageSessionState) -> list[str]:
    missing = []
    if not state.symptoms:
        missing.append("symptoms (what issue you are seeing and any deadline/impact)")
    if not state.device_details:
        missing.append("device_details (device model, OS, or location)")
    return missing