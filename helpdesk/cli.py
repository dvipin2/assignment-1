"""Command-line chat.

  python -m helpdesk.cli                       # anonymous user
  python -m helpdesk.cli --employee EMP-1004   # simulated signed-in employee (synthetic)
  python -m helpdesk.cli --nlu llm             # use the Groq LLM extractor (needs GROQ_API_KEY)
  python -m helpdesk.cli --debug               # print the dialogue state after every turn
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

from .dialogue import DialogueManager
from .llm_nlu import build_extractor
from .services import Services

def write_transcript(history: list[dict], path: Path, title: str = "Live session") -> Path:
    """Save a conversation (state.history) as a Markdown transcript for the report."""
    lines = [f"# {title}", "", f"_Saved {datetime.now():%Y-%m-%d %H:%M}_", ""]
    for turn in history:
        if turn["role"] == "user":
            lines += [f"**User:** {turn['text']}", ""]
        else:
            lines += ["**Assistant:**", "```", turn["text"], "```", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path

def main() -> None:
    ap = argparse.ArgumentParser(description="IT Helpdesk Triage Assistant (Group 164)")
    ap.add_argument("--employee", help="synthetic employee id, e.g. EMP-1004")
    ap.add_argument("--nlu", choices=["rules", "llm"], default="rules")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--save", metavar="FILE", help="save the conversation as Markdown when you quit, e.g. transcripts/live.md")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING, format="%(levelname)s %(message)s")

    services = Services()
    dm = DialogueManager(services, extractor=build_extractor(args.nlu, services.rules))
    state = dm.start_session(employee_id=args.employee)
    print(f"IT Helpdesk Triage Assistant  (session {state.session_id}, NLU: {args.nlu}). Type 'quit' to exit.\n")
    while True:
        try:
            text = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.strip().lower() in {"quit", "exit"}:
            break
        reply = dm.handle(state.session_id, text)
        print(f"Bot: {reply.text}\n")
        if args.debug:
            snapshot = {k: v for k, v in reply.state.to_dict().items() if k != "history"}
            print("STATE:", json.dumps(snapshot, indent=2), "\n")
    if args.save:
        saved = write_transcript(dm.sessions[state.session_id].history, Path(args.save), f"Live session {state.session_id}")
        print(f"Transcript saved to {saved}")


if __name__ == "__main__":
    main()
