"""One place that wires the assistant together (used by the CLI, Streamlit app, tests and evaluation)."""
from __future__ import annotations

import os
from typing import Optional

from .assistant import HelpdeskTriageAssistant
from .extractor import TriageExtractor
from .mock_services import DATA_DIR, MockAssetService, MockDiagnosticService, MockTicketStore


def build_assistant(
    use_llm: Optional[bool] = None,
    ticket_path: Optional[str] = None,
    llm_config=None,
) -> HelpdeskTriageAssistant:
    """Offline (rule-based) by default. Set use_llm=True or env HELPDESK_USE_LLM=true for Ollama/Groq."""
    if use_llm is None:
        use_llm = os.getenv("HELPDESK_USE_LLM", "false").strip().lower() in {"1", "true", "yes"}
    llm_fn = None
    if use_llm:
        from .llm_client import build_llm_fn  # imported lazily so offline mode needs no network libs

        llm_fn = build_llm_fn(llm_config)
    fail = [c for c in os.getenv("HELPDESK_FAIL_CHECKS", "").split(",") if c.strip()]
    return HelpdeskTriageAssistant(
        extractor=TriageExtractor(llm_fn=llm_fn),
        diagnostics=MockDiagnosticService(fail_checks=fail),
        ticket_store=MockTicketStore(ticket_path or os.getenv("HELPDESK_TICKET_PATH", str(DATA_DIR / "tickets.json"))),
        assets=MockAssetService(),
    )
