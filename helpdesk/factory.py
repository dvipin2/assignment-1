"""One place that wires the assistant together (used by the CLI, Streamlit app, tests and evaluation)."""
from __future__ import annotations

import os
from typing import Callable, Optional

from .assistant import HelpdeskTriageAssistant
from .extractor import TriageExtractor
from .llm_client import build_llm_fn
from .mock_services import DATA_DIR, MockAssetService, MockDiagnosticService, MockTicketStore


def build_assistant(
    ticket_path: Optional[str] = None,
    llm_config=None,
    llm_fn: Optional[Callable[[str, str], str]] = None,
) -> HelpdeskTriageAssistant:
    """Build the assistant around an LLM extractor (Ollama by default, see .env.example).

    `llm_fn` lets tests inject a scripted stand-in for the model; production code never passes it.
    """
    llm_fn = llm_fn or build_llm_fn(llm_config)
    fail = [c for c in os.getenv("HELPDESK_FAIL_CHECKS", "").split(",") if c.strip()]
    return HelpdeskTriageAssistant(
        extractor=TriageExtractor(llm_fn=llm_fn),
        diagnostics=MockDiagnosticService(fail_checks=fail),
        ticket_store=MockTicketStore(ticket_path or os.getenv("HELPDESK_TICKET_PATH", str(DATA_DIR / "tickets.json"))),
        assets=MockAssetService(),
    )
