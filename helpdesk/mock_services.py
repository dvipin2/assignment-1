import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class MockDiagnosticService:
    def __init__(self, fail_next_check: bool = False):
        self.fail_next_check = fail_next_check

    def run_diagnostics(
        self,
        device_details: Optional[str],
        symptoms: Optional[str],
        tried_fixes: List[str],
    ) -> List[Dict[str, Any]]:
        if self.fail_next_check:
            self.fail_next_check = False
            return [
                {
                    "check": "endpoint_telemetry_probe",
                    "status": "error",
                    "error": "Mock diagnostic service timed out (HTTP 503 simulated).",
                    "recommended_step": None,
                }
            ]

        text = f"{device_details or ''} {symptoms or ''}".lower()
        tried_lower = {f.lower() for f in tried_fixes}

        if "vpn" in text:
            candidate_step = "Verify split-tunnel routing and captive portal login"
            already_tried = any("vpn" in f and "restart" in f for f in tried_lower)
            return [
                {
                    "check": "vpn_gateway_reachability",
                    "status": "ok",
                    "detail": "VPN gateway reachable; periodic keepalive drop detected.",
                    "recommended_step": None if already_tried else candidate_step,
                }
            ]

        if "wi-fi" in text or "wifi" in text or "boot" in text:
            step = "Run local power/network reset and collect system diagnostic logs"
            if any("smc" in f or "power" in f or "toggle" in f for f in tried_lower):
                step = "Escalate hardware/network check to L2 support"
            return [
                {
                    "check": "hardware_connectivity_probe",
                    "status": "ok",
                    "detail": "Mock probe completed; prior user-tried steps noted.",
                    "recommended_step": step,
                }
            ]

        return [
            {
                "check": "general_client_health",
                "status": "ok",
                "detail": "Basic mock health check recorded.",
                "recommended_step": "Capture exact error code or screenshot if issue persists",
            }
        ]


class MockTicketStore:
    def __init__(self, storage_path: str = "artifacts/mock_tickets.json"):
        self.storage_path = Path(storage_path)
        self._tickets: List[Dict[str, Any]] = []
        if self.storage_path.exists():
            self._tickets = json.loads(self.storage_path.read_text(encoding="utf-8"))

    def create_ticket(
        self,
        session_id: str,
        device_details: str,
        symptoms: str,
        tried_fixes: List[str],
        diagnostic_results: List[Dict[str, Any]],
        priority: str,
    ) -> Dict[str, Any]:
        ticket_id = f"INC-{uuid.uuid4().hex[:6].upper()}"
        record = {
            "ticket_id": ticket_id,
            "session_id": session_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "OPEN",
            "priority": priority,
            "device_details": device_details,
            "symptoms": symptoms,
            "tried_fixes": tried_fixes,
            "diagnostic_results": diagnostic_results,
        }
        self._tickets.append(record)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(json.dumps(self._tickets, indent=2), encoding="utf-8")
        return record