"""Slot extraction with an LLM, validated by deterministic code.

Pipeline for every user message
    1. The LLM is asked for the GEPA-tuned JSON
       (scope, device_details, symptoms, tried_fixes, priority, reasoning). The LLM is required.
    2. `parse_with_rules` runs on the same message as a *validator / gap filler*: every value the
       LLM returns is re-checked against `nlu` (supported OS list, canonical fixes, ID formats),
       and fields the model left empty are filled from the message where a rule can do so safely.
    3. If the model is unreachable or keeps returning invalid JSON, `ExtractorUnavailable` is raised
       and the assistant tells the user so - it never guesses and never acts on a failed extraction.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import nlu
from .state import TriageSessionState

DEFAULT_PROMPT_PATH = Path(__file__).resolve().parent.parent / "artifacts" / "gepa-it-triage-prompt.md"
_FALLBACK_PROMPT = (
    "Extract IT helpdesk triage details as JSON with keys: "
    "scope, device_details, symptoms, tried_fixes, priority, reasoning."
)
_REQUIRED_KEYS = {"scope", "device_details", "symptoms", "tried_fixes"}
_EMPTY = {"", "n/a", "na", "none", "unknown", "null"}


def load_gepa_prompt(path: str | Path = DEFAULT_PROMPT_PATH) -> str:
    prompt_path = Path(path)
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8").strip()
    return _FALLBACK_PROMPT


def _extract_json_block(text: str) -> Dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise ValueError(f"No JSON object found in extractor response: {text!r}")
    json_str = re.sub(r",\s*([}\]])", r"\1", match.group(0))  # tolerate trailing commas
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in extractor response: {json_str!r}") from exc
    if not isinstance(data, dict):
        raise ValueError("Extractor response is not a JSON object")
    return data


class ExtractorUnavailable(Exception):
    """The language model could not be reached or did not return usable JSON."""


def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return None if text.lower() in _EMPTY else text


# --------------------------------------------------------------------------- #
def parse_with_rules(msg: str, state: Optional[TriageSessionState] = None) -> Dict[str, Any]:
    """Deterministic signal detection used to validate / complete the LLM output. Pure function."""
    model, dtype, implied_os = nlu.detect_device(msg)
    os_name = nlu.detect_os(msg) or implied_os
    category = nlu.detect_category(msg)
    cue = nlu.has_symptom_cue(msg)
    have_issue = bool(state and state.symptoms)

    symptoms = None
    if cue or category != "other" or not have_issue:
        # only treat the message as (new) issue text if it really describes a problem
        symptoms = nlu.symptom_clause(msg)
    if not nlu.has_it_signal(msg) and not have_issue:
        symptoms = None

    return {
        "scope": "out_of_scope" if nlu.is_out_of_scope(msg) else "in_scope",
        "os": os_name,
        "unsupported_os": nlu.detect_unsupported_os(msg),
        "device_type": dtype,
        "device_model": model,
        "symptoms": symptoms,
        "category": category,
        "has_symptom_cue": cue,
        "location": nlu.detect_location(msg),
        "signals": nlu.detect_signals(msg),
        "impact_note": nlu.detect_impact_note(msg),
        "fixes": nlu.extract_fixes(msg),
        "asset_tag": nlu.find_asset_tag(msg),
        "employee_id": nlu.find_employee_id(msg),
        "mode": "llm",
        "error": None,
    }


class TriageExtractor:
    MAX_ATTEMPTS = 2  # one retry when the model returns malformed JSON

    def __init__(self, llm_fn: Callable[[str, str], str], prompt_path: str | Path = DEFAULT_PROMPT_PATH):
        if llm_fn is None:
            raise ValueError("TriageExtractor requires an LLM function (see helpdesk.llm_client.build_llm_fn).")
        self.system_prompt = load_gepa_prompt(prompt_path)
        self.llm_fn = llm_fn

    def extract(self, state: TriageSessionState, user_message: str) -> Dict[str, Any]:
        ext = parse_with_rules(user_message, state)
        recent = "\n".join(f"{m['role'].capitalize()}: {m['content']}" for m in state.history[state.history_start:][-6:])
        context = (
            f"Current State -> device={state.device_details}, symptoms={state.symptoms}, "
            f"tried_fixes={state.tried_fixes}\nRecent Turns:\n{recent or 'None'}"
        )
        prompt = f"Conversation Context:\n{context}\n\nLatest User Message:\n{user_message}\n\nReturn valid JSON only."

        last_error: Optional[Exception] = None
        for _ in range(self.MAX_ATTEMPTS):
            try:
                raw = self.llm_fn(self.system_prompt, prompt)
            except Exception as exc:  # network error, timeout, rate limit ...
                raise ExtractorUnavailable(f"{type(exc).__name__}: {exc}"[:300]) from exc
            try:
                data = _extract_json_block(raw)
                if not _REQUIRED_KEYS.issubset(data):
                    raise ValueError(f"LLM JSON missing keys: {sorted(_REQUIRED_KEYS - set(data))}")
                return self._merge(ext, data, state, user_message)
            except ValueError as exc:
                last_error = exc
        raise ExtractorUnavailable(f"Model returned unusable output twice: {last_error}"[:300])

    # ------------------------------------------------------------------ #
    @staticmethod
    def _merge(ext: Dict[str, Any], data: Dict[str, Any], state: TriageSessionState, user_message: str) -> Dict[str, Any]:
        ext["mode"] = "llm"
        ext["llm_priority"] = _clean(data.get("priority"))  # advisory only; policy.py decides

        scope = (_clean(data.get("scope")) or "").lower()
        if scope == "out_of_scope" and not nlu.has_it_signal(" ".join(filter(None, [ext.get("symptoms") or "", data.get("symptoms") or ""]))):
            ext["scope"] = "out_of_scope"
        elif ext["scope"] != "out_of_scope":
            ext["scope"] = "in_scope"

        device_text = _clean(data.get("device_details")) or ""
        if device_text:
            model, dtype, implied = nlu.detect_device(device_text)
            ext["os"] = nlu.detect_os(device_text) or implied or ext["os"]
            ext["device_model"] = model or ext["device_model"]
            ext["device_type"] = dtype or ext["device_type"]
            ext["unsupported_os"] = nlu.detect_unsupported_os(device_text) or ext["unsupported_os"]

        llm_symptoms = _clean(data.get("symptoms"))
        if llm_symptoms and (ext["symptoms"] or not state.symptoms):
            ext["symptoms"] = llm_symptoms
            if ext["category"] == "other":
                ext["category"] = nlu.detect_category(llm_symptoms)

        raw_fixes = data.get("tried_fixes")
        items: List[str] = (
            [x.strip() for x in raw_fixes.split(",")] if isinstance(raw_fixes, str)
            else [str(x).strip() for x in raw_fixes] if isinstance(raw_fixes, list) else []
        )
        known = {fid for fid, _ in ext["fixes"]}
        # Grounding guard: an LLM-reported fix is only accepted if the user actually said something
        # that supports it (prevents the model from "remembering" fixes the user never mentioned).
        said = " ".join([m["content"] for m in state.history[state.history_start:] if m["role"] == "user"] + [user_message]).lower()
        for item in items:
            if item.lower() in _EMPTY:
                continue
            words = [w for w in re.findall(r"[a-z0-9]+", item.lower()) if len(w) > 3]
            # the action word (first one) must be in what the user said, not just the object ("Outlook")
            if not words or words[0][:5] not in said:
                continue
            canon = nlu.canonical_fix(item)
            if canon:
                if canon[0] not in known:
                    known.add(canon[0])
                    ext["fixes"].append(canon)
            else:
                ext["fixes"].append((None, item))
        return ext
