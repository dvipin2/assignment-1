"""Command-line chat. Offline by default; `python cli.py --llm` uses the configured Ollama/Groq model."""
import argparse
import uuid

from helpdesk.factory import build_assistant
from helpdesk.state import TriageSessionState


def main() -> None:
    parser = argparse.ArgumentParser(description="IT Helpdesk Triage Assistant (CLI)")
    parser.add_argument("--llm", action="store_true", help="use the LLM extractor (see .env.example) instead of offline rules")
    parser.add_argument("--fail-diagnostics", action="store_true", help="make the first diagnostic run time out (demo of error handling)")
    parser.add_argument("--debug", action="store_true", help="print internal events after every turn")
    args = parser.parse_args()

    assistant = build_assistant(use_llm=args.llm)
    if args.fail_diagnostics:
        assistant.diagnostics.arm_failure()
    state = TriageSessionState(session_id=f"sess-{uuid.uuid4().hex[:8]}")
    print(f"IT Helpdesk Triage Assistant - extractor: {'LLM' if args.llm else 'offline rules'} (type 'exit' to quit)")
    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.lower() in {"exit", "quit"}:
            break
        print(f"\nAssistant: {assistant.handle_turn(state, user_input)}")
        if args.debug:
            print(f"\n[debug] {state.last_events}")


if __name__ == "__main__":
    main()
