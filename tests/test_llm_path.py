"""The LLM path: GEPA-style JSON is merged but still validated by the deterministic rules."""
import json


def fake_llm(payload):
    return lambda system, user: "```json\n" + json.dumps(payload) + "\n```"


def test_llm_json_is_used_and_validated(make_chat):
    c = make_chat(fake_llm({"scope": "in_scope", "device_details": "Windows 11 laptop",
                            "symptoms": "VPN disconnects every 10 minutes",
                            "tried_fixes": "restarted the VPN app", "priority": "P4", "reasoning": "x"}))
    r = c.say("vpn keeps dropping on my windows 11 laptop, restarted the vpn app")
    assert c.state.extractor_mode == "llm"
    assert c.state.priority == "P2"                                   # policy rules win over the LLM's P4
    assert c.state.tried_fix_ids == ["restart_vpn_app"] and "Shall I raise a ticket" in r


def test_llm_hallucinated_fix_is_rejected(make_chat):
    c = make_chat(fake_llm({"scope": "in_scope", "device_details": "Windows 11 laptop",
                            "symptoms": "VPN disconnects", "tried_fixes": "reinstalled the VPN client, flushed DNS",
                            "priority": "P2", "reasoning": "x"}))
    c.say("my vpn disconnects on my windows 11 laptop")
    assert c.state.tried_fixes == []                                  # the user never said these


def test_llm_out_of_scope_is_respected(make_chat):
    c = make_chat(fake_llm({"scope": "out_of_scope", "device_details": "N/A", "symptoms": "N/A",
                            "tried_fixes": "N/A", "priority": "N/A", "reasoning": "HR"}))
    assert "only help with IT" in c.say("what is the lunch menu today?")
    assert c.tickets == []


def test_llm_fix_needs_the_action_word_not_just_the_object(make_chat):
    """Regression (real-model run): 'Restarted Outlook' was accepted because the user said 'Outlook'."""
    c = make_chat(fake_llm({"scope": "in_scope", "device_details": "Windows laptop", "symptoms": "cannot send email in Outlook",
                            "tried_fixes": "Cleared Outlook cache, Restarted Outlook", "priority": "P2", "reasoning": "x"}))
    c.say("My Windows laptop cannot send email in Outlook, I already cleared the Outlook cache")
    assert c.state.tried_fix_ids == ["clear_outlook_cache"]


def test_llm_fix_supported_by_user_wording_is_kept(make_chat):
    c = make_chat(fake_llm({"scope": "in_scope", "device_details": "Windows laptop", "symptoms": "cannot send email in Outlook",
                            "tried_fixes": "Cleared Outlook cache", "priority": "P2", "reasoning": "x"}))
    c.say("My Windows laptop cannot send email in Outlook, I already cleared the Outlook cache")
    assert c.state.tried_fix_ids == ["clear_outlook_cache"]
