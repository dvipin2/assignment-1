"""Scripted stand-in for the language model, used ONLY by the test-suite.

Unit tests must not depend on a running Ollama server or on non-deterministic model output, so this
test double answers in the same JSON contract as the GEPA prompt (scope, device_details, symptoms,
tried_fixes, priority, reasoning). It is never imported by production code.
"""
import json
import re

from helpdesk import nlu
from helpdesk.extractor import parse_with_rules


def scripted_llm(system_prompt: str, user_prompt: str) -> str:
    message = re.search(r"Latest User Message:\n(.*)\n\nReturn valid JSON only\.", user_prompt, re.S).group(1)
    ext = parse_with_rules(message)
    device = nlu.describe_device(ext["device_model"], ext["device_type"], ext["os"])
    fixes = ", ".join(label for _, label in ext["fixes"])
    return json.dumps(
        {
            "scope": ext["scope"],
            "device_details": device or "N/A",
            "symptoms": ext["symptoms"] or "N/A",
            "tried_fixes": fixes or "N/A",
            "priority": "N/A",
            "reasoning": "scripted test double",
        }
    )
