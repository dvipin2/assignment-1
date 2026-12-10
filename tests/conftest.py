import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.factory import build_assistant  # noqa: E402
from helpdesk.state import TriageSessionState  # noqa: E402


class Chat:
    """Tiny helper: send messages, keep transcript, expose state + services."""

    def __init__(self, tmp_path, llm_fn=None):
        self.assistant = build_assistant(use_llm=False, ticket_path=str(tmp_path / "tickets.json"))
        if llm_fn is not None:
            self.assistant.extractor.llm_fn = llm_fn
        self.state = TriageSessionState(session_id="test-session")
        self.transcript = []

    def say(self, message):
        reply = self.assistant.handle_turn(self.state, message)
        self.transcript.append((message, reply))
        return reply

    @property
    def tickets(self):
        return self.assistant.ticket_store.list_tickets()


@pytest.fixture
def chat(tmp_path):
    return Chat(tmp_path)


@pytest.fixture
def make_chat(tmp_path):
    return lambda llm_fn=None: Chat(tmp_path, llm_fn)
