import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.dialogue import DialogueManager  # noqa: E402
from helpdesk.services import Services  # noqa: E402


@pytest.fixture
def make_dm(tmp_path):
    """Factory: a DialogueManager with an isolated ticket file and optional injected faults."""
    def _make(faults=None, employee=None):
        services = Services(ticket_file=tmp_path / "tickets.json", faults=set(faults or []))
        dm = DialogueManager(services)
        state = dm.start_session(employee_id=employee)
        return dm, state.session_id
    return _make
