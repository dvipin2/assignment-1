"""Dialogue state: everything the assistant remembers about one conversation.

The state is a plain dataclass so it is easy to print, test, and save as JSON.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Optional


class Stage(str, Enum):
    """Where the conversation is in the triage workflow (a small state machine)."""

    COLLECTING = "collecting"                          # gathering issue/device details
    AWAITING_DEVICE_CHOICE = "awaiting_device_choice"  # user has 2+ registered devices
    AWAITING_CONFIRMATION = "awaiting_confirmation"    # summary shown, waiting for yes/no
    CLOSED = "closed"                                  # ticket raised or issue resolved


@dataclass
class Device:
    os: Optional[str] = None           # "Windows" | "macOS" | "Linux"
    os_version: Optional[str] = None   # e.g. "11", "14", "Ubuntu 22.04"
    device_type: Optional[str] = None  # "laptop" | "desktop"
    model: Optional[str] = None        # e.g. "MacBook Pro"
    asset_tag: Optional[str] = None    # e.g. "LT-1001" (set only after a registry lookup)

    def label(self) -> str:
        parts = []
        if self.model:
            parts.append(self.model)
        elif self.device_type:
            parts.append(self.device_type)
        os_part = " ".join(p for p in (self.os, self.os_version) if p)
        if os_part:
            parts.append(f"({os_part})" if parts else os_part)
        if self.asset_tag:
            parts.append(f"[{self.asset_tag}]")
        return " ".join(parts) if parts else "unknown device"


@dataclass
class DiagnosticResult:
    check: str
    status: str                       # "ok" | "issue_found" | "error"
    detail: str
    error_code: Optional[str] = None  # e.g. "TIMEOUT" when status == "error"


@dataclass
class TriageState:
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    employee_id: Optional[str] = None
    stage: Stage = Stage.COLLECTING
    turn_count: int = 0

    # --- slots ---
    issue_category: Optional[str] = None
    symptom: Optional[str] = None
    device: Device = field(default_factory=Device)
    location: Optional[str] = None
    urgency_high: bool = False
    urgency_reason: Optional[str] = None
    impact: Optional[str] = None       # user-stated impact: blocked|severe|degraded|minor
    impact_reason: Optional[str] = None  # the user's words that set the impact
    multi_user: bool = False

    # --- fix memory ---
    tried_fixes: list[str] = field(default_factory=list)     # user's own words
    tried_fix_ids: list[str] = field(default_factory=list)   # mapped to the fix knowledge base
    suggested_fix_id: Optional[str] = None                   # last self-help step we offered

    # --- tool results / outcome ---
    diagnostics: list[DiagnosticResult] = field(default_factory=list)
    diagnostics_stale: bool = True     # True -> must (re)run before the summary
    priority: Optional[str] = None
    priority_reasons: list[str] = field(default_factory=list)
    device_candidates: list[dict] = field(default_factory=list)
    ticket_id: Optional[str] = None

    history: list[dict] = field(default_factory=list)       # [{"role": "user"|"bot", "text": ...}]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["stage"] = self.stage.value
        return data

    def new_issue(self) -> "TriageState":
        """Fresh state for a new problem in the same session (keeps who the user is)."""
        fresh = TriageState(session_id=self.session_id, employee_id=self.employee_id)
        fresh.turn_count = self.turn_count
        fresh.history = self.history
        return fresh
