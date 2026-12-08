"""Optional LLM-based extractor (Groq, OpenAI-compatible API).

Same interface as RuleExtractor: parse(text, state) -> NLUResult.
Design choices:
  * The LLM only EXTRACTS slots. It never decides priority, never creates tickets
    and never writes replies, so it cannot invent IDs or diagnostic results.
  * Dialogue acts (yes/no/reset) and IDs (asset tags, ticket numbers) still come
    from the deterministic rules - regexes are more reliable for those.
  * Every LLM value is validated against the allowed values in rules.json.
  * Any failure (no key, timeout, bad JSON) falls back to the rule-based result.
  * The system prompt can be replaced by a prompt optimised offline with DSPy/GEPA
    (see prompt-tuning notebook) via HELPDESK_LLM_INSTRUCTIONS_FILE.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Optional

import requests

from .nlu import NLUResult, RuleExtractor

log = logging.getLogger("helpdesk")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-20b"
IMPACTS = {"blocked", "severe", "degraded", "minor"}

SYSTEM_PROMPT = """You extract IT helpdesk triage details from the user's latest message.
Use the conversation state only to resolve references; extract only what the LATEST message says.
Respect corrections ("actually Windows, not Mac" -> os = Windows). Never invent values: use null if not stated.
Return ONLY a JSON object with these keys:
  category: one of {categories} or null
  symptom: short description of the problem in the user's words, or null
  os: one of "Windows", "macOS", "Linux" or null
  os_version: string or null
  model: device model string or null
  device_type: "laptop" | "desktop" | null
  location: like "floor 3" or null
  urgency_high: true if the user mentions urgency/deadline, false if they say it is not urgent, else null
  impact: "blocked" (cannot work), "severe" (very frequent recurring), "degraded", "minor" (cosmetic) or null
  multi_user: true if several people are affected, else null
  tried_fixes: list of troubleshooting steps the user says they ALREADY tried (their wording), [] if none
  out_of_scope: true if the request is not an IT problem (e.g. HR leave, facilities), else false
"""


class GroqExtractor:
    def __init__(self, rules: dict, api_key: str, model: str = DEFAULT_MODEL, timeout: float = 20.0,
                 session: Optional[requests.Session] = None):
        self.rules = rules
        self.fallback = RuleExtractor(rules)
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.http = session or requests.Session()
        instructions_file = os.environ.get("HELPDESK_LLM_INSTRUCTIONS_FILE")
        template = Path(instructions_file).read_text(encoding="utf-8") if instructions_file else SYSTEM_PROMPT
        self.system_prompt = template.replace("{categories}", ", ".join(rules["categories"]))

    def parse(self, text: str, state=None) -> NLUResult:
        base = self.fallback.parse(text, state)
        try:
            data = self._call(text, state)
        except Exception as exc:  # network error, timeout, bad JSON ...
            log.warning("LLM extraction failed (%s); using rule-based result", exc)
            base.source = "rules(fallback)"
            return base
        return self._merge(base, data)

    def _call(self, text: str, state) -> dict:
        context = "none"
        if state is not None:
            context = json.dumps({"issue_category": state.issue_category, "device": vars(state.device),
                                  "location": state.location, "tried_fixes": state.tried_fixes,
                                  "stage": state.stage.value})
        resp = self.http.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "temperature": 0,
                  "messages": [{"role": "system", "content": self.system_prompt},
                               {"role": "user", "content": f"STATE: {context}\nMESSAGE: {text}"}]},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise ValueError("no JSON object in LLM output")
        return json.loads(match.group(0))

    def _merge(self, base: NLUResult, d: dict) -> NLUResult:
        """Take validated LLM slot values; keep rule-based dialogue acts and IDs."""
        r = base
        r.source = f"llm:{self.model}"
        if d.get("category") in self.rules["categories"]:
            r.category = d["category"]
            r.symptom = d.get("symptom") or r.symptom
        if d.get("os") in self.rules["supported_os"] and not r.unsupported_os:
            r.os, r.os_version = d["os"], d.get("os_version")
        for key in ("model", "location"):
            if isinstance(d.get(key), str) and d[key].strip():
                setattr(r, key, d[key].strip())
        if d.get("device_type") in ("laptop", "desktop"):
            r.device_type = d["device_type"]
        if isinstance(d.get("urgency_high"), bool):
            r.urgency_high = d["urgency_high"]
            r.urgency_reason = r.urgency_reason or "stated by user"
        if d.get("impact") in IMPACTS:
            r.impact = d["impact"]
            r.impact_reason = r.impact_reason or "stated by user"
        if d.get("multi_user") is True:
            r.multi_user = True
        if isinstance(d.get("tried_fixes"), list) and not r.tried_that:
            r.tried_fixes = [str(x).strip() for x in d["tried_fixes"] if str(x).strip()]
        if d.get("out_of_scope") is True and not r.category:
            r.out_of_scope = True
        return r


def build_extractor(kind: str, rules: dict):
    if kind == "llm":
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            log.warning("GROQ_API_KEY not set - using the rule-based extractor")
            return RuleExtractor(rules)
        return GroqExtractor(rules, key, model=os.environ.get("HELPDESK_LLM_MODEL", DEFAULT_MODEL))
    return RuleExtractor(rules)
