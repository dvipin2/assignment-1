"""Command-line chat. Requires a running LLM backend (Ollama by default, see .env.example)."""
import argparse
import uuid

from helpdesk.factory import build_assistant
from helpdesk.llm_client import LLMConfig, ollama_status
from helpdesk.state import TriageSessionState


def main() -> None:
    parser = argparse.ArgumentParser(description="IT Helpdesk Triage Assistant (CLI)")
    parser.add_argument("--fail-diagnostics", action="store_true", help="make the first diagnostic run time out (demo of error handling)")
    parser.add_argument("--debug", action="store_true", help="print internal events after every turn")
    args = parser.parse_args()

    cfg = LLMConfig.from_env()
    if cfg.provider == "ollama":
        print(f"[llm] {ollama_status(cfg.base_url, cfg.model)}")
    print(f"[llm] provider={cfg.provider} model={cfg.model}")

    assistant = build_assistant(llm_config=cfg)
    if args.fail_diagnostics:
        assistant.diagnostics.arm_failure()
    state = TriageSessionState(session_id=f"sess-{uuid.uuid4().hex[:8]}")
    print("IT Helpdesk Triage Assistant (type 'exit' to quit)")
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
