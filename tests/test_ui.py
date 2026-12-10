"""Smoke test of the Streamlit UI using Streamlit's headless AppTest runner."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from tests.scripted_llm import scripted_llm

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_ui_chat_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("HELPDESK_TICKET_PATH", str(tmp_path / "tickets.json"))
    monkeypatch.setattr("helpdesk.factory.build_llm_fn", lambda cfg=None: scripted_llm)  # no real model in tests
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    at.chat_input[0].set_value("My Windows 11 laptop VPN keeps disconnecting").run()
    assert not at.exception
    assert any("Shall I raise a ticket" in m.markdown[0].value for m in at.chat_message if m.markdown)
    at.chat_input[0].set_value("yes").run()
    assert any("INC-10001" in m.markdown[0].value for m in at.chat_message if m.markdown)
