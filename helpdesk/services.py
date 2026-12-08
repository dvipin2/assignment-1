"""Mock back-end services (synthetic data only).

- AssetRegistry   : LOOKUP  - asset tag / employee -> device details
- DiagnosticService: ACTION - runs canned diagnostic checks, with fault injection
- TicketService   : WRITE   - creates/reads tickets in a JSON file (idempotent create)

Failures are raised as ServiceError(code, message) so the dialogue manager can
report them honestly instead of inventing results.

Fault injection (for demos/tests): env HELPDESK_FAULTS, comma separated, e.g.
  HELPDESK_FAULTS="diag:*"                  every diagnostic times out
  HELPDESK_FAULTS="diag:vpn_gateway_check"  one check times out
  HELPDESK_FAULTS="ticket_create"           ticket service is down
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .state import DiagnosticResult

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def load_json(name: str, data_dir: Path = DATA_DIR) -> dict:
    with open(data_dir / name, encoding="utf-8") as fh:
        data = json.load(fh)
    data.pop("_comment", None)
    return data


class ServiceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def parse_faults(raw: Optional[str]) -> set[str]:
    return {f.strip() for f in (raw or "").split(",") if f.strip()}


class AssetRegistry:
    def __init__(self, data: dict):
        self.assets = data["assets"]
        self.employees = data["employees"]

    def lookup(self, asset_tag: str) -> dict:
        tag = asset_tag.upper()
        if tag not in self.assets:
            raise ServiceError("NOT_FOUND", f"No asset with tag {tag} in the registry.")
        return {"asset_tag": tag, **self.assets[tag]}

    def assets_for_employee(self, employee_id: Optional[str]) -> list[dict]:
        if not employee_id:
            return []
        emp = self.employees.get(employee_id.upper())
        if not emp:
            raise ServiceError("NOT_FOUND", f"No employee {employee_id} in the registry.")
        return [self.lookup(tag) for tag in emp["assets"]]


class DiagnosticService:
    def __init__(self, data: dict, faults: Optional[set[str]] = None):
        self.data = data
        self.faults = faults or set()

    def run(self, check: str, os_name: Optional[str], location: Optional[str]) -> DiagnosticResult:
        """Never raises: a failed check comes back as status='error' with an error_code."""
        if "diag:*" in self.faults or f"diag:{check}" in self.faults:
            return DiagnosticResult(check, "error", "Diagnostic service did not respond (injected fault).", "TIMEOUT")
        spec = self.data.get(check)
        if spec is None:
            return DiagnosticResult(check, "error", f"Unknown diagnostic check '{check}'.", "UNKNOWN_CHECK")
        result = (spec.get("by_location", {}).get(location or "")
                  or spec.get("by_os", {}).get(os_name or "")
                  or spec.get("default"))
        if result is None:
            return DiagnosticResult(check, "error", f"No check available for OS '{os_name}'.", "UNSUPPORTED")
        return DiagnosticResult(check, result["status"], result["detail"], result.get("error_code"))


class TicketService:
    """JSON-file ticket store. create() is idempotent per idempotency_key."""

    def __init__(self, path: Path, faults: Optional[set[str]] = None):
        self.path = Path(path)
        self.faults = faults or set()
        self._lock = threading.Lock()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def _save(self, tickets: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(tickets, fh, indent=2)
        tmp.replace(self.path)

    def create(self, payload: dict, idempotency_key: str) -> dict:
        if "ticket_create" in self.faults:
            raise ServiceError("SERVICE_UNAVAILABLE", "Ticket service is unavailable (injected fault).")
        with self._lock:
            tickets = self._load()
            for t in tickets:
                if t["idempotency_key"] == idempotency_key:
                    return t  # same confirmation sent twice -> same ticket, no duplicate
            ticket = {
                "ticket_id": f"INC-{1001 + len(tickets)}",
                "status": "open",
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "idempotency_key": idempotency_key,
                **payload,
            }
            tickets.append(ticket)
            self._save(tickets)
            return ticket

    def get(self, ticket_id: str) -> dict:
        for t in self._load():
            if t["ticket_id"] == ticket_id.upper():
                return t
        raise ServiceError("NOT_FOUND", f"No ticket {ticket_id.upper()} found.")


class Services:
    """Bundle of all mock services, built from the data folder."""

    def __init__(self, data_dir: Path = DATA_DIR, ticket_file: Optional[Path] = None, faults: Optional[set[str]] = None):
        faults = parse_faults(os.environ.get("HELPDESK_FAULTS")) if faults is None else faults
        ticket_file = ticket_file or Path(os.environ.get("HELPDESK_TICKET_FILE", data_dir.parent / "runtime" / "tickets.json"))
        self.rules = load_json("rules.json", data_dir)
        self.fixes = load_json("fixes.json", data_dir)
        self.assets = AssetRegistry(load_json("assets.json", data_dir))
        self.diagnostics = DiagnosticService(load_json("diagnostics.json", data_dir), faults)
        self.tickets = TicketService(ticket_file, faults)
