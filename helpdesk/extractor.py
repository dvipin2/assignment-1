import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional
import re
from typing import Any, Dict

from .state import TriageSessionState


def load_gepa_prompt(path: str = "artifacts/gepa-it-triage-prompt.md") -> str:
    prompt_path = Path(path)
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8").strip()
    return (
        "Extract IT helpdesk triage details as JSON with keys: "
        "scope, device_details, symptoms, tried_fixes, priority, reasoning."
    )


def _extract_json_block(text: str) -> Dict[str, Any]:
    cleaned = text.strip()

    # Remove optional ```json ... ``` or ``` ... ``` fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise ValueError(f"No JSON object found in extractor response: {text!r}")

    json_str = match.group(0)

    # Remove trailing commas before '}' or ']' (outside strings)
    json_str = re.sub(r",\s*([}\]])", r"\1", json_str)

    try:
        return json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in extractor response: {json_str!r}") from exc


class TriageExtractor:
    def __init__(
        self,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        prompt_path: str = "artifacts/gepa-it-triage-prompt.md",
    ):
        self.system_prompt = load_gepa_prompt(prompt_path)
        self.llm_fn = llm_fn

    def extract(self, state: TriageSessionState, user_message: str) -> Dict[str, Any]:
        recent_turns = "\n".join(
            f"{m['role'].capitalize()}: {m['content']}" for m in state.history[-6:]
        )
        context_summary = (
            f"Current State -> scope={state.scope}, device_details={state.device_details}, "
            f"symptoms={state.symptoms}, tried_fixes={state.tried_fixes}, priority={state.priority}\n"
            f"Recent Turns:\n{recent_turns or 'None'}"
        )

        if self.llm_fn is None:
            return self._heuristic_extract(user_message)

        user_prompt = (
            f"Conversation Context:\n{context_summary}\n\n"
            f"Latest User Message:\n{user_message}\n\n"
            "Return valid JSON only."
        )
        raw = self.llm_fn(self.system_prompt, user_prompt)
        return _extract_json_block(raw)

    def _heuristic_extract(self, msg: str) -> Dict[str, Any]:
        lower = msg.lower()
        if any(k in lower for k in ["leave", "sick leave", "payroll", "salary", "cafeteria", "ac ", "air conditioning"]):
            return {
                "scope": "out_of_scope",
                "device_details": "",
                "symptoms": "",
                "tried_fixes": [],
                "priority": "N/A",
                "reasoning": "Request is outside IT helpdesk triage scope.",
            }

        device = ""
        for label, needle in [
            ("MacBook Pro", "macbook pro"),
            ("MacBook Air", "macbook air"),
            ("Windows 11 laptop", "windows 11"),
            ("ThinkPad (Linux)", "thinkpad"),
            ("Dell XPS", "dell xps"),
            ("iPhone", "iphone"),
        ]:
            if needle in lower:
                device = label
                break

        fixes = []
        for phrase in ["restarted the vpn app", "restart vpn app", "smc reset", "cleared the outlook cache", "toggled wi-fi", "rebooted"]:
            if phrase in lower:
                fixes.append(phrase)

        priority = "P3"
        if any(w in lower for w in ["won't boot", "cannot boot", "demo", "urgent", "outage", "down"]):
            priority = "P1" if ("demo" in lower or "urgent" in lower or "won't boot" in lower) else "P2"

        return {
            "scope": "in_scope",
            "device_details": device,
            "symptoms": msg.strip(),
            "tried_fixes": fixes,
            "priority": priority,
            "reasoning": "Extracted via fallback rules.",
        }