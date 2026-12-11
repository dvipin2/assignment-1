"""Unit tests for the deterministic NLU/policy helpers."""
import pytest

from helpdesk import nlu
from helpdesk.policy import compute_priority
from helpdesk.state import TriageSessionState


@pytest.mark.parametrize("text,expected", [
    ("it's Windows, not Mac", "Windows"),
    ("my MacBook Pro", "macOS"),
    ("Windows 11 laptop", "Windows 11"),
    ("running Ubuntu", "Linux"),
    ("not a mac, a thinkpad on linux", "Linux"),
    ("the VPN is down", None),
])
def test_detect_os(text, expected):
    assert nlu.detect_os(text) == expected


@pytest.mark.parametrize("text,expected_ids", [
    ("I already restarted the VPN app", ["restart_vpn_app"]),
    ("I installed a VPN update", ["update_software"]),
    ("I installed the latest update", ["update_software"]),
    ("I checked for VPN updates", []),
    ("I removed my Wi-Fi network", ["forget_network"]),
    ("I forgot my Wi-Fi password", []),
    ("I quit the app", ["restart_app"]),
    ("I removed the printer", ["readd_printer"]),
    ("I re-added the shared calendar", []),
    ("Tried holding the power button for 15 seconds and SMC reset", ["power_hold", "smc_reset"]),
    ("my laptop is getting restarted after 5 mins automatically", []),   # a symptom, not a fix
    ("should I restart the VPN app?", []),                              # a question, not a fix
    ("I haven't restarted it yet", []),                                 # negated
    ("it is not urgent, rebooted already", ["reboot_device"]),
    ("the app restarted itself", []),
    ("I rebooted and cleared the Outlook cache", ["clear_outlook_cache", "reboot_device"]),
])
def test_extract_fixes(text, expected_ids):
    assert sorted(i for i, _ in nlu.extract_fixes(text)) == sorted(expected_ids)


def test_reply_classification():
    assert nlu.classify_reply("yes") == "confirm"
    assert nlu.classify_reply("Yes, go ahead") == "confirm"
    assert nlu.classify_reply("no thanks") == "cancel"
    assert nlu.classify_reply("yes but make it a Mac") == "other"
    assert nlu.classify_reply("please retry") == "retry"


def test_out_of_scope_only_when_no_it_signal():
    assert nlu.is_out_of_scope("how many sick leaves do I have")
    assert not nlu.is_out_of_scope("I'm on leave but my vpn is down")
    assert not nlu.is_out_of_scope("my mac won't boot")                 # 'ac ' inside 'mac ' must not match


def test_priority_rules():
    s = TriageSessionState(session_id="x", category="printer", symptoms="printer jams")
    assert compute_priority(s)[0] == "P4"
    s.org_wide = True
    assert compute_priority(s)[0] == "P1"


def test_boot_phrases_are_boot_category():
    from helpdesk import nlu
    for t in ["My laptop LT-1042 will not boot.", "my laptop is not getting turned on", "my pc does not start", "laptop won't turn on"]:
        assert nlu.detect_category(t) == "boot", t


def test_ticket_followup_detection():
    from helpdesk import nlu
    assert nlu.is_ticket_followup("when will the ticket get resolved ?")
    assert not nlu.is_ticket_followup("my printer is jammed")
