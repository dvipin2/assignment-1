"""Unit tests for the NLU, policy, services and the LLM extractor (HTTP mocked)."""
import json

import pytest

from helpdesk.llm_nlu import GroqExtractor
from helpdesk.nlu import RuleExtractor, extract_tried_fixes, preprocess
from helpdesk.policy import TriagePolicy
from helpdesk.services import AssetRegistry, ServiceError, Services, TicketService
from helpdesk.state import TriageState


@pytest.fixture(scope="module")
def services(tmp_path_factory):
    return Services(ticket_file=tmp_path_factory.mktemp("t") / "tickets.json", faults=set())


# ------------------------------------------------------------------ NLU
@pytest.mark.parametrize("text,os_name,model", [
    ("It's a Windows 11 laptop", "Windows", None),
    ("my MacBook Pro won't boot", "macOS", "MacBook Pro"),
    ("it's actually Windows, not Mac", "Windows", None),
    ("ThinkPad running Ubuntu 22.04", "Linux", "ThinkPad"),
])
def test_device_extraction(services, text, os_name, model):
    r = RuleExtractor(services.rules).parse(preprocess(text))
    assert r.os == os_name and r.model == model


@pytest.mark.parametrize("text,expected", [
    ("I already restarted the VPN app.", ["restarted the VPN app"]),
    ("Tried holding the power button for 15 seconds and SMC reset.", ["holding the power button for 15 seconds", "SMC reset"]),
    ("Switched USB ports once, doesn't really stop my work.", ["Switched USB ports once"]),
    ("I tried to connect but it fails", []),
])
def test_tried_fix_extraction(text, expected):
    assert extract_tried_fixes(preprocess(text)) == expected


def test_multi_detail_single_message(services):
    r = RuleExtractor(services.rules).parse(preprocess(
        "Urgent - my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button and SMC reset."))
    assert (r.category, r.os, r.urgency_high) == ("boot", "macOS", True)
    assert len(r.tried_fixes) == 2


def test_out_of_scope_detection(services):
    r = RuleExtractor(services.rules).parse("How many sick leaves do I have left?")
    assert r.out_of_scope and r.oos_topic == "HR" and r.category is None


# ------------------------------------------------------------------ policy
@pytest.mark.parametrize("category,impact,urgent,multi,expected", [
    ("boot", None, True, False, "P1"),        # blocked(3) + urgent(1) = 4
    ("vpn", "severe", False, False, "P2"),    # 2
    ("email", None, False, False, "P3"),      # degraded 1
    ("app_crash", "minor", False, False, "P4"),
    ("app_crash", None, False, True, "P2"),   # 1 + team(1) = 2
])
def test_priority_rules(services, category, impact, urgent, multi, expected):
    policy = TriagePolicy(services.rules, services.fixes)
    st = TriageState(issue_category=category, impact=impact, urgency_high=urgent, multi_user=multi,
                     urgency_reason="x", impact_reason="x")
    assert policy.compute_priority(st)[0] == expected


def test_next_fix_skips_tried_and_wrong_os(services):
    policy = TriagePolicy(services.rules, services.fixes)
    st = TriageState(issue_category="vpn")
    st.device.os = "macOS"
    st.tried_fix_ids = ["vpn_restart"]
    assert policy.next_fix(st)["id"] == "vpn_update"   # adapter_power is Windows-only


def test_fix_matching_maps_user_words(services):
    policy = TriagePolicy(services.rules, services.fixes)
    assert policy.match_fix_ids("email", "cleared the Outlook cache") == ["outlook_cache"]


# ------------------------------------------------------------------ services
def test_asset_lookup_not_found(services):
    with pytest.raises(ServiceError) as err:
        services.assets.lookup("LT-9999")
    assert err.value.code == "NOT_FOUND"


def test_ticket_create_is_idempotent(tmp_path):
    ts = TicketService(tmp_path / "t.json")
    a = ts.create({"priority": "P3"}, idempotency_key="k1")
    b = ts.create({"priority": "P3"}, idempotency_key="k1")
    c = ts.create({"priority": "P2"}, idempotency_key="k2")
    assert a["ticket_id"] == b["ticket_id"] != c["ticket_id"]
    assert len(json.loads((tmp_path / "t.json").read_text())) == 2


def test_diagnostic_location_rule(services):
    r = services.diagnostics.run("wifi_controller_diag", "Linux", "floor 3")
    assert r.status == "error" and r.error_code == "TIMEOUT"


# ------------------------------------------------------------------ LLM extractor (no network)
class FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self.content}}]}


class FakeSession:
    def __init__(self, content=None, exc=None):
        self.content, self.exc = content, exc

    def post(self, *a, **kw):
        if self.exc:
            raise self.exc
        return FakeResponse(self.content)


def test_llm_values_are_validated(services):
    content = json.dumps({"category": "vpn", "os": "Windows", "os_version": "11", "impact": "catastrophic",
                          "tried_fixes": ["restarted the router"], "out_of_scope": False})
    ex = GroqExtractor(services.rules, "k", session=FakeSession(content))
    r = ex.parse("vpn broken on win 11, restarted the router")
    assert r.category == "vpn" and r.os == "Windows"
    assert r.impact is None                    # invalid value rejected
    assert r.source.startswith("llm:")


def test_llm_failure_falls_back_to_rules(services):
    ex = GroqExtractor(services.rules, "k", session=FakeSession(exc=TimeoutError("timeout")))
    r = ex.parse("my VPN drops on Windows 11")
    assert r.source == "rules(fallback)" and r.category == "vpn" and r.os == "Windows"
