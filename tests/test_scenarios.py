"""Scenario tests T1-T8: the five assignment use cases (UC-01..UC-05) plus asset disambiguation,
priority escalation and ticket-status lookup. Each test is deterministic: the model is replaced by tests/scripted_llm.py."""


def test_t1_uc01_multi_turn_slot_filling_and_fix_memory(chat):
    r1 = chat.say("Hi, my corporate VPN keeps disconnecting every 10 minutes.")
    assert "operating system" in r1 or "Which device" in r1          # asks for the missing device/OS
    assert chat.state.os is None and chat.tickets == []

    r2 = chat.say("It's a Windows 11 laptop, and I already restarted the VPN app.")
    assert chat.state.os == "Windows 11"
    assert chat.state.tried_fix_ids == ["restart_vpn_app"]
    assert "vpn_gateway_check" in r2 and "network_adapter_diag" in r2   # both mock checks ran
    assert "Suggested next step: Restart the VPN" not in r2           # tried fix not re-suggested
    assert "Not suggesting (you already tried): Restarted VPN app" in r2
    assert "Proposed priority: P2" in r2
    assert chat.tickets == [] and chat.state.awaiting_confirmation    # nothing written before confirmation

    r3 = chat.say("yes")
    assert "INC-10001" in r3 and len(chat.tickets) == 1
    assert chat.tickets[0]["tried_fixes"] == ["Restarted VPN app"]


def test_t2_uc02_many_details_in_one_message(chat):
    r = chat.say("Urgent—my MacBook Pro won't boot before a client demo at 2 PM. "
                 "Tried holding the power button for 15 seconds and SMC reset.")
    s = chat.state
    assert s.os == "macOS" and s.device_model == "MacBook Pro" and s.category == "boot"
    assert s.tried_fix_ids == ["power_hold", "smc_reset"] and s.deadline
    assert "hardware_power_diag" in r
    assert s.priority == "P1" and "client demo at 2 PM" in s.priority_reason
    assert "Shall I raise a ticket" in r and chat.tickets == []        # no redundant questions, confirmation asked


def test_t3_uc03_user_correction_updates_state_and_rechecks(chat):
    chat.say("Outlook crashes when opening shared calendars on my Mac.")
    assert chat.state.os == "macOS"
    first_diag = [d["check"] for d in chat.state.diagnostic_results]
    assert first_diag == ["macos_outlook_check"]

    r = chat.say("Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache.")
    s = chat.state
    assert s.os == "Windows"
    assert [d["check"] for d in s.diagnostic_results] == ["windows_outlook_profile_diag"]   # re-run for the new OS
    assert "clear_outlook_cache" in s.tried_fix_ids
    assert "OS: macOS -> Windows" in r and "re-ran the diagnostics" in r
    assert "Mac" not in s.symptoms                                    # stale macOS wording removed
    assert "Suggested next step: Clear the Outlook cache" not in r    # cache clearing not re-suggested
    assert s.awaiting_confirmation and chat.tickets == []


def test_t4_uc04_diagnostic_service_error_is_reported_not_faked(chat):
    chat.assistant.diagnostics.arm_failure()
    r = chat.say("My laptop Wi-Fi keeps dropping on floor 3. My asset tag is LT-1042.")
    assert "FAILED" in r and "timed out" in r
    failed = [d for d in chat.state.diagnostic_results if d["status"] == "error"]
    assert failed and "detail" not in failed[0]                       # no fabricated reading
    assert chat.state.os == "Linux" and chat.state.location == "Floor 3" and chat.state.asset["asset_tag"] == "LT-1042"
    assert "retry" in r.lower() and chat.state.awaiting_confirmation  # ticket flow still usable

    r2 = chat.say("retry")
    assert "FAILED" not in r2 and "wifi_controller_diag [warn]" in r2
    chat.say("yes")
    assert len(chat.tickets) == 1


def test_t5_uc05_out_of_scope_request(chat):
    r = chat.say("Can you check how many sick leaves I have left next week?")
    assert "only help with IT" in r
    assert chat.state.symptoms is None and chat.tickets == []
    assert not any(ch.isdigit() for ch in r)                           # no invented balance


def test_t6_ambiguous_employee_devices_are_disambiguated(chat):
    r = chat.say("Something is slow, my employee id is EMP-1002")
    assert "2 devices" in r and "LT-1043" in r and "PH-3001" in r
    assert chat.state.pending_choice
    r2 = chat.say("the second one")
    assert chat.state.asset["asset_tag"] == "PH-3001" and chat.state.os == "iOS"
    assert "Shall I raise a ticket" in r2


def test_t7_priority_is_recomputed_when_urgency_is_retracted(chat):
    chat.say("My MacBook Air won't boot, urgent, I have a client demo today")
    assert chat.state.priority == "P1"
    r = chat.say("Actually it's not urgent, I can wait")
    assert chat.state.priority == "P2" and "Proposed priority: P2" in r


def test_t8_ticket_status_lookup_found_and_not_found(chat):
    chat.say("My printer keeps jamming. It is a printer on floor 2")
    chat.say("yes")
    assert "status OPEN" in chat.say("what is the status of INC-10001?")
    missing = chat.say("check INC-99999")
    assert "couldn't find any ticket" in missing


def test_t9_correction_removes_old_platform_wording(chat):
    chat.say("My Mac cannot send email in Outlook.")
    r = chat.say("Sorry, it is actually a Windows laptop, not a Mac.")
    assert "Mac cannot" not in r and "Windows" in r


def test_t10_question_after_ticket_is_not_a_new_issue(chat):
    chat.say("My Windows 11 laptop VPN keeps disconnecting.")
    chat.say("yes")
    r = chat.say("when will the ticket get resolved ?")
    assert "INC-10001" in r and "resolution time" in r
    assert "Shall I raise" not in r and len(chat.tickets) == 1
