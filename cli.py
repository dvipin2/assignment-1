import os
import uuid

from helpdesk.assistant import HelpdeskTriageAssistant
from helpdesk.extractor import TriageExtractor
from helpdesk.llm_client import build_llm_fn
from helpdesk.mock_services import MockDiagnosticService, MockTicketStore
from helpdesk.state import TriageSessionState


def main() -> None:
    use_mock_llm = os.getenv("USE_MOCK_LLM", "false").strip().lower() in {"1", "true", "yes"}
    llm_fn = None if use_mock_llm else build_llm_fn()
    print(f"Using {'mock' if use_mock_llm else 'real'} LLM function: {llm_fn}")
    assistant = HelpdeskTriageAssistant(
        extractor=TriageExtractor(llm_fn=llm_fn),
        diagnostics=MockDiagnosticService(),
        ticket_store=MockTicketStore(),
    )
    state = TriageSessionState(session_id=f"sess-{uuid.uuid4().hex[:8]}")
    print("IT Helpdesk Triage Assistant (type 'exit' to quit)")
    while True:
        user_input = input("\nYou: ").strip()
        if not user_input or user_input.lower() in {"exit", "quit"}:
            break
        print(f"\nAssistant: {assistant.handle_turn(state, user_input)}")


if __name__ == "__main__":
    main()