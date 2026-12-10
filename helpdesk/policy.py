"""Business rules: required slots, deterministic priority and the fix playbook.

The LLM never decides priority or which fix to recommend: both come from the explicit rules
below, so results are explainable and reproducible.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from . import nlu
from .state import TriageSessionState

PRIORITY_BY_CATEGORY = {"vpn": "P2", "email": "P2", "boot": "P2", "network": "P3", "crash": "P3", "slow": "P4", "printer": "P4", "other": "P4"}
_BLOCKED_PHRASES = ("won't boot", "wont boot", "cannot boot", "can't boot", "not booting", "no power", "black screen", "can't log in", "cannot log in", "locked out", "no internet", "no network", "cannot connect", "can't connect")


def compute_priority(state: TriageSessionState) -> Tuple[str, str]:
    """Return (P1..P4, human-readable reason). Pure function of the state."""
    category = state.category or "other"
    text = (state.symptoms or "").lower()
    blocked = category == "boot" or any(p in text for p in _BLOCKED_PHRASES)

    if state.org_wide:
        return "P1", "Impact reported for many users / an outage."
    if state.deadline and (blocked or category in {"vpn", "email", "boot", "network"}):
        note = f" ({state.impact_note})" if state.impact_note else ""
        return "P1", f"Work is blocked or a critical service is affected and there is an imminent deadline{note}."
    if blocked:
        return "P2", "The device or service is unusable for the user."
    base = PRIORITY_BY_CATEGORY.get(category, "P4")
    if state.deadline and base in {"P3", "P4"}:
        return "P2", "Deadline pressure raises a normally lower-priority issue."
    reasons = {
        "P2": f"'{category}' is a business-critical service for a single user.",
        "P3": f"'{category}' issue with a workaround available.",
        "P4": "Minor issue affecting one user with no deadline.",
    }
    return base, reasons[base]


def missing_required_slots(state: TriageSessionState) -> List[str]:
    """Slots we must have before diagnostics: 'issue' and (for computers/phones) 'os'."""
    missing: List[str] = []
    if not state.symptoms:
        missing.append("issue")
    peripheral = state.device_type in nlu.PERIPHERAL_TYPES or state.category == "printer"
    if not peripheral and not state.os:
        missing.append("os" if state.device_type or state.device_model else "device")
    return missing


# --- fix playbook ------------------------------------------------------------------------ #
_ESCALATE = ("escalate_l2", "Escalate to L2 hardware support (no safe self-service steps remain)")


def playbook(category: str, os_name: Optional[str]) -> List[Tuple[str, str]]:
    fam = nlu.family(os_name)
    if category == "vpn":
        return [
            ("restart_vpn_app", "Restart the VPN client and reconnect"),
            ("reboot_device", "Reboot the device"),
            ("update_software", "Update the VPN client to the latest approved version"),
            ("check_split_tunnel", "Verify split-tunnel routing and captive-portal login on the local network"),
        ]
    if category == "network":
        return [
            ("toggle_wifi", "Toggle Wi-Fi off and on"),
            ("forget_network", "Forget and rejoin the corporate Wi-Fi network"),
            ("reboot_device", "Reboot the device"),
            ("update_software", "Update the Wi-Fi driver / OS network components"),
        ]
    if category == "boot":
        steps = [("power_hold", "Hold the power button for 15 seconds to drain residual power, then power on")]
        if fam == "macOS":
            steps.append(("smc_reset", "Reset the SMC / NVRAM following the Apple support steps"))
        else:
            steps.append(("check_peripherals", "Disconnect all peripherals and the dock, then try again"))
        return steps + [_ESCALATE]
    if category == "email":
        if fam == "macOS":
            return [
                ("restart_outlook", "Quit and reopen Outlook"),
                ("clear_outlook_cache", "Clear the Outlook cache (Outlook > Preferences > Reset Recent Addresses / rebuild identity)"),
                ("readd_account", "Remove and re-add the mail account"),
            ]
        return [
            ("restart_outlook", "Close and reopen Outlook"),
            ("clear_outlook_cache", "Clear the Outlook cache (%localappdata%\\Microsoft\\Outlook)"),
            ("new_profile", "Create a new Outlook profile via Control Panel > Mail"),
        ]
    if category == "crash":
        return [
            ("restart_app", "Restart the application"),
            ("update_software", "Update the application to the latest version"),
            ("reinstall_app", "Reinstall the application"),
            ("reboot_device", "Reboot the device"),
        ]
    if category == "slow":
        return [
            ("reboot_device", "Reboot the device"),
            ("close_apps", "Close unused applications and check the Task Manager / Activity Monitor for heavy processes"),
            ("update_software", "Install pending OS updates"),
        ]
    if category == "printer":
        return [
            ("restart_printer", "Power-cycle the printer"),
            ("check_cables", "Check the network / USB cable connection"),
            ("readd_printer", "Remove and re-add the printer driver"),
        ]
    return [
        ("reboot_device", "Reboot the device"),
        ("capture_error", "Capture the exact error message or a screenshot"),
    ]


def recommend_next_step(state: TriageSessionState) -> Tuple[Optional[str], List[str]]:
    """First playbook step the user has NOT tried yet, plus labels of steps skipped as already tried."""
    tried = set(state.tried_fix_ids)
    skipped: List[str] = []
    for fix_id, text in playbook(state.category or "other", state.os):
        if fix_id in tried:
            label = nlu.FIX_LABELS.get(fix_id, text)
            skipped.append(next((f for f in state.tried_fixes if f.lower().startswith(label.lower()[:8])), label))
            continue
        return text, skipped
    return None, skipped
