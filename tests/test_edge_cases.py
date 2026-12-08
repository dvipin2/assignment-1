"""Negative / edge-input tests (D4 requires at least two)."""
import json

from helpdesk.state import Stage


def test_empty_input_is_handled(make_dm):
    dm, sid = make_dm()
    reply = dm.handle(sid, "   ")
    assert "didn't receive any text" in reply.text
    assert reply.state.stage == Stage.COLLECTING


def test_gibberish_asks_for_the_problem(make_dm):
    dm, sid = make_dm()
    reply = dm.handle(sid, "asdf qwerty zzz")
    assert "describe the IT problem" in reply.text
    assert reply.state.issue_category is None


def test_very_long_input_is_truncated_not_crashing(make_dm):
    dm, sid = make_dm()
    reply = dm.handle(sid, "my vpn drops " + "x" * 5000)
    assert reply.state.issue_category == "vpn"
    assert len(reply.state.history[0]["text"]) <= 1000


def test_unsupported_os_is_rejected_and_reasked(make_dm):
    dm, sid = make_dm()
    reply = dm.handle(sid, "Outlook keeps crashing on my Windows 7 desktop")
    assert "Windows 7 is not a supported" in reply.text
    assert "Which operating system" in reply.text
    assert reply.state.device.os is None


def test_ticket_service_down_claims_nothing(make_dm, tmp_path):
    dm, sid = make_dm(faults=["ticket_create"])
    dm.handle(sid, "My MacBook Air won't boot")
    reply = dm.handle(sid, "yes")
    assert "SERVICE_UNAVAILABLE" in reply.text and "No ticket has been raised" in reply.text
    assert reply.state.ticket_id is None
    assert reply.state.stage == Stage.AWAITING_CONFIRMATION  # user can retry
    assert not (tmp_path / "tickets.json").exists()


def test_all_diagnostics_fail_no_fabricated_readings(make_dm):
    dm, sid = make_dm(faults=["diag:*"])
    reply = dm.handle(sid, "VPN keeps disconnecting on my Windows 11 laptop")
    assert all(d.status == "error" for d in reply.state.diagnostics)
    assert "reachable" not in reply.text and "power saving is enabled" not in reply.text
    assert "NO reading" in reply.text


def test_no_ticket_without_explicit_yes(make_dm, tmp_path):
    dm, sid = make_dm()
    dm.handle(sid, "Printer on floor 2 is jammed")
    reply = dm.handle(sid, "no")
    assert "NOT raised a ticket" in reply.text
    assert reply.state.ticket_id is None
    assert not (tmp_path / "tickets.json").exists()


def test_change_during_confirmation_reshows_summary_instead_of_creating(make_dm, tmp_path):
    dm, sid = make_dm()
    dm.handle(sid, "Slack crashes on my Windows 11 laptop")
    reply = dm.handle(sid, "yes but the whole team is affected")
    assert reply.state.ticket_id is None            # changed data must be re-confirmed
    assert reply.state.stage == Stage.AWAITING_CONFIRMATION
    assert "Priority changed from P3 to P2" in reply.text


def test_duplicate_confirmation_does_not_duplicate_ticket(make_dm, tmp_path):
    dm, sid = make_dm()
    dm.handle(sid, "My Windows laptop VPN drops")
    first = dm.handle(sid, "yes").state.ticket_id
    again = dm.handle(sid, "yes")
    assert first is not None
    assert f"ticket {first} is raised" in again.text
    tickets = json.loads((tmp_path / "tickets.json").read_text())
    assert len(tickets) == 1


def test_unknown_ticket_status_lookup(make_dm):
    dm, sid = make_dm()
    reply = dm.handle(sid, "what's the status of INC-9999?")
    assert "couldn't find a ticket with ID INC-9999" in reply.text


def test_ticket_status_lookup_after_creation(make_dm):
    dm, sid = make_dm()
    dm.handle(sid, "My MacBook Pro won't boot")
    tid = dm.handle(sid, "yes").state.ticket_id
    reply = dm.handle(sid, f"status of {tid}")
    assert tid in reply.text and "status 'open'" in reply.text


def test_user_says_issue_resolved(make_dm, tmp_path):
    dm, sid = make_dm()
    dm.handle(sid, "Teams keeps crashing on my Mac")
    reply = dm.handle(sid, "Never mind, it's working now")
    assert reply.state.stage == Stage.CLOSED and reply.state.ticket_id is None
    assert not (tmp_path / "tickets.json").exists()


def test_start_over_clears_state(make_dm):
    dm, sid = make_dm()
    dm.handle(sid, "My VPN drops on Windows 11")
    reply = dm.handle(sid, "start over")
    assert reply.state.issue_category is None and reply.state.device.os is None


def test_unknown_employee_falls_back_to_asking(make_dm):
    dm, sid = make_dm(employee="EMP-0000")
    reply = dm.handle(sid, "Zoom won't open")
    assert "Which operating system" in reply.text
