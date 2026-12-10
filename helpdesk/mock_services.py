"""Mock back-end services (synthetic data only, no network, no credentials).

* MockAssetService      - LOOKUP: device registry by asset tag / employee id
* MockDiagnosticService - LOOKUP/ACTION: synthetic diagnostic checks with fault injection
* MockTicketStore       - WRITE: JSON-file backed ticket store (create / get / list)

Every service can be told to fail so that error handling is demonstrable and testable.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class MockServiceError(Exception):
    """Base class for simulated back-end failures."""


class AssetServiceUnavailable(MockServiceError):
    pass


class TicketWriteError(MockServiceError):
    pass


# --------------------------------------------------------------------------- #
class MockAssetService:
    def __init__(self, data_path: Optional[Path] = None, unavailable: bool = False):
        path = Path(data_path) if data_path else DATA_DIR / "assets.json"
        self._assets: List[Dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["assets"]
        self.unavailable = unavailable

    def _check(self) -> None:
        if self.unavailable:
            raise AssetServiceUnavailable("Asset registry did not respond (simulated HTTP 503).")

    def by_asset_tag(self, tag: str) -> Optional[Dict[str, Any]]:
        self._check()
        return next((dict(a) for a in self._assets if a["asset_tag"] == tag.upper()), None)

    def by_employee(self, employee_id: str) -> List[Dict[str, Any]]:
        self._check()
        return [dict(a) for a in self._assets if a["employee_id"] == employee_id.upper()]


# --------------------------------------------------------------------------- #
# Synthetic readings, keyed by check name -> function(os_family) -> (status, detail)
def _wifi(os_fam: Optional[str]):
    return "warn", f"Wi-Fi controller ({os_fam or 'unknown OS'}) shows repeated roaming de-authentication events in the last hour."


def _adapter(os_fam: Optional[str]):
    return "ok", "Network adapter driver is current; link MTU 1400; DHCP lease valid."


READINGS = {
    "vpn_gateway_check": lambda o: ("warn", "VPN gateway is reachable; session keep-alive timeouts recorded roughly every 10 minutes."),
    "network_adapter_diag": _adapter,
    "wifi_controller_diag": _wifi,
    "hardware_power_diag": lambda o: ("warn", "Unexpected power-off events found in the last 24h; battery health 78%." if o != "macOS" else "Power management log shows an unclean shutdown; SMC thermal sensors responding."),
    "windows_outlook_profile_diag": lambda o: ("warn", "Outlook profile OST file is large (9.8 GB) and last sync reported a cache mismatch."),
    "macos_outlook_check": lambda o: ("warn", "Outlook for Mac identity database shows an incomplete index."),
    "outlook_web_check": lambda o: ("ok", "Outlook on the web (OWA) is reachable for this mailbox."),
    "app_crash_log_scan": lambda o: ("warn", "Recent crash dumps found for the reported application (faulting module: unknown)."),
    "system_resource_check": lambda o: ("warn", "Memory usage 91%; disk free space 6%."),
    "print_spooler_check": lambda o: ("warn", "Print spooler has 3 stuck jobs in the queue."),
    "general_client_health": lambda o: ("ok", "Basic client health check completed; no anomalies detected."),
}


def checks_for(category: str, os_family: Optional[str]) -> List[str]:
    if category == "vpn":
        return ["vpn_gateway_check", "network_adapter_diag"]
    if category == "network":
        return ["wifi_controller_diag", "network_adapter_diag"]
    if category == "boot":
        return ["hardware_power_diag"]
    if category == "email":
        return [{"Windows": "windows_outlook_profile_diag", "macOS": "macos_outlook_check"}.get(os_family or "", "outlook_web_check")]
    if category == "crash":
        return ["app_crash_log_scan"]
    if category == "slow":
        return ["system_resource_check"]
    if category == "printer":
        return ["print_spooler_check"]
    return ["general_client_health"]


class MockDiagnosticService:
    """Runs synthetic checks. `arm_failure()` makes the next run time out (once) so a retry works."""

    def __init__(self, fail_checks: Iterable[str] = (), fail_once: bool = True):
        self.fail_checks = set(fail_checks)
        self.fail_once = fail_once

    def arm_failure(self, checks: Iterable[str] = ("*",)) -> None:
        self.fail_checks = set(checks)

    @property
    def armed(self) -> bool:
        return bool(self.fail_checks)

    def run_diagnostics(self, category: str, os_name: Optional[str]) -> List[Dict[str, Any]]:
        os_family = os_name.split()[0] if os_name else None
        results: List[Dict[str, Any]] = []
        for name in checks_for(category, os_family):
            if "*" in self.fail_checks or name in self.fail_checks:
                if self.fail_once:
                    self.fail_checks.discard(name)
                    self.fail_checks.discard("*")
                results.append(
                    {
                        "check": name,
                        "status": "error",
                        "error": "Diagnostic service timed out after 30s (simulated HTTP 504). No reading was obtained.",
                    }
                )
                continue
            status, detail = READINGS[name](os_family)
            results.append({"check": name, "status": status, "detail": detail + " [synthetic reading]"})
        return results


# --------------------------------------------------------------------------- #
class MockTicketStore:
    def __init__(self, storage_path: str | os.PathLike = DATA_DIR / "tickets.json"):
        self.storage_path = Path(storage_path)
        self.fail_next_write = False
        self._tickets: List[Dict[str, Any]] = []
        if self.storage_path.exists():
            try:
                self._tickets = json.loads(self.storage_path.read_text(encoding="utf-8")) or []
            except (json.JSONDecodeError, OSError):
                self._tickets = []

    def arm_write_failure(self) -> None:
        self.fail_next_write = True

    def create_ticket(self, **fields: Any) -> Dict[str, Any]:
        if self.fail_next_write:
            self.fail_next_write = False
            raise TicketWriteError("Ticket database rejected the write (simulated HTTP 500). Nothing was saved.")
        next_number = 10001 + len(self._tickets)
        record = {
            "ticket_id": f"INC-{next_number}",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": "OPEN",
            **fields,
        }
        updated = self._tickets + [record]
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.storage_path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(updated, fh, indent=2)
            os.replace(tmp, self.storage_path)
        except OSError as exc:
            raise TicketWriteError(f"Could not persist ticket: {exc}") from exc
        self._tickets = updated
        return record

    def get_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        return next((dict(t) for t in self._tickets if t["ticket_id"] == ticket_id.upper()), None)

    def list_tickets(self) -> List[Dict[str, Any]]:
        return [dict(t) for t in self._tickets]
