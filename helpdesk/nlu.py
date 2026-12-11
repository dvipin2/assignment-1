"""Deterministic language understanding for the helpdesk assistant.

Everything in this module is rule based (regular expressions + small lexicons). It is
used in two ways:

* as the **validator/normaliser** behind the LLM extractor, so that values the LLM returns are
  always checked against the project's own rules (supported OS list, canonical fixes, ID
  formats ...) before they reach the dialogue state, and
* as the dialogue-management helpers that must not depend on a model (yes/no/retry
  classification for the confirmation gate, ID detection, scope keywords).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------- #
# Operating systems and devices
# --------------------------------------------------------------------------- #
SUPPORTED_OS = ("Windows 11", "Windows 10", "macOS", "Linux", "iOS", "Android")

# Order matters: more specific patterns first, overlapping later matches are dropped.
_OS_PATTERNS: List[Tuple[str, str]] = [
    ("Windows 11", r"windows\s*11|win\s*11"),
    ("Windows 10", r"windows\s*10|win\s*10"),
    ("Windows", r"windows"),
    ("macOS", r"mac\s?os|os\s?x|macbook(?:\s+(?:pro|air))?|imac|\bmac\b"),
    ("Linux", r"linux|ubuntu|fedora|debian"),
    ("iOS", r"\bios\b|iphone|ipad"),
    ("Android", r"android|pixel|galaxy"),
]

_UNSUPPORTED_OS = re.compile(
    r"windows\s*(?:xp|vista|7|8(?:\.1)?|95|98|me|2000)\b|win\s*(?:xp|7)\b|mac\s?os\s*(?:9|8)\b|os\s?x\s*10\.[0-8]\b",
    re.I,
)

_NEGATION_BEFORE = re.compile(
    r"(?:\bnot|isn'?t|wasn'?t|rather than|instead of|no longer|never)\s+(?:a|an|the|on|my|running)?\s*$",
    re.I,
)

# (model label, device type, OS implied by the model, regex)
_DEVICE_PATTERNS: List[Tuple[Optional[str], str, Optional[str], str]] = [
    ("MacBook Pro", "laptop", "macOS", r"macbook\s*pro"),
    ("MacBook Air", "laptop", "macOS", r"macbook\s*air"),
    ("MacBook", "laptop", "macOS", r"macbook"),
    ("iMac", "desktop", "macOS", r"\bimac\b"),
    ("ThinkPad", "laptop", None, r"thinkpad"),
    ("Dell XPS", "laptop", None, r"dell\s*xps"),
    ("Dell Latitude", "laptop", None, r"latitude"),
    ("HP EliteBook", "laptop", None, r"elitebook"),
    ("iPhone", "phone", "iOS", r"iphone"),
    ("iPad", "tablet", "iOS", r"ipad"),
    ("Android phone", "phone", "Android", r"\bpixel\b|\bgalaxy\b|android phone"),
    (None, "printer", None, r"printer|scanner|copier"),
    (None, "monitor", None, r"monitor|external display"),
    (None, "peripheral", None, r"keyboard|mouse|headset|webcam|docking station|dock\b"),
    (None, "laptop", None, r"laptop|notebook"),
    (None, "desktop", None, r"desktop|workstation|\bpc\b"),
    (None, "phone", None, r"\bphone\b|mobile"),
    (None, "computer", None, r"computer|machine"),
]
PERIPHERAL_TYPES = {"printer", "monitor", "peripheral"}


def _drop_overlaps(found: List[Tuple[int, int, str]]) -> List[Tuple[int, int, str]]:
    kept: List[Tuple[int, int, str]] = []
    for s, e, label in found:
        if not any(s < ke and ks < e for ks, ke, _ in kept):
            kept.append((s, e, label))
    return sorted(kept)


def detect_os(text: str) -> Optional[str]:
    """Return the OS the user is *actually* on (latest non-negated mention wins)."""
    lower = text.lower()
    found: List[Tuple[int, int, str]] = []
    for label, pattern in _OS_PATTERNS:
        for m in re.finditer(pattern, lower):
            found.append((m.start(), m.end(), label))
    chosen: Optional[str] = None
    for start, _end, label in _drop_overlaps(found):
        if _NEGATION_BEFORE.search(lower[max(0, start - 18):start]):
            continue
        chosen = label
    return chosen


def detect_unsupported_os(text: str) -> Optional[str]:
    m = _UNSUPPORTED_OS.search(text)
    return m.group(0).strip().title() if m else None


def detect_device(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (model, device_type, os_implied_by_model)."""
    lower = text.lower()
    for model, dtype, os_name, pattern in _DEVICE_PATTERNS:
        m = re.search(pattern, lower)
        if m and not _NEGATION_BEFORE.search(lower[max(0, m.start() - 18):m.start()]):
            return model, dtype, os_name
    return None, None, None


def family(os_name: Optional[str]) -> Optional[str]:
    return os_name.split()[0] if os_name else None


def describe_device(model: Optional[str], dtype: Optional[str], os_name: Optional[str]) -> Optional[str]:
    if model:
        return f"{model} ({os_name})" if os_name else model
    if dtype and os_name:
        return f"{os_name} {dtype}"
    if dtype:
        return dtype
    if os_name:
        return f"{os_name} device"
    return None


# --------------------------------------------------------------------------- #
# Issue category
# --------------------------------------------------------------------------- #
_CATEGORY_PATTERNS: List[Tuple[str, str]] = [
    ("vpn", r"\bvpn\b|globalprotect|anyconnect|forticlient"),
    ("email", r"outlook|e-?mail|calendar|exchange"),
    (
        "boot",
        r"(?:won'?t|will\s+not|doesn'?t|does\s+not|can'?t|cannot|can\s+not|(?:is|are|was)?\s*not(?:\s+getting)?)\s+(?:be\s+)?"
        r"(?:boot\w*|start\w*|turn\w*\s+on|turned\s+on|power\w*\s+on|switch\w*\s+on)|"
        r"not\s+booting|no\s+power|black\s+screen|doesn'?t\s+(?:boot|turn\s+on|start)|boot\s*(?:loop|failure)|"
        r"restart\w*.{0,30}automatically|keeps?\s+(?:restarting|rebooting)|reboots?\s+(?:itself|randomly)",
    ),
    ("network", r"wi-?fi|wireless|\bnetwork\b|internet|ethernet|\blan\b|connectivity"),
    ("printer", r"printer|printing|scanner|\bprint\b"),
    ("crash", r"crash|freez|\bhang|not\s+responding|keeps\s+closing|blue\s+screen|bsod"),
    ("slow", r"\bslow|\blag|performance|sluggish|high\s+cpu|overheat"),
]

_SYMPTOM_CUES = re.compile(
    r"crash|disconnect|drop|slow|freez|hang|won'?t|can'?t|cannot|error|fail|not\s+work|doesn'?t|stuck|keeps|"
    r"blue\s+screen|locked|no\s+internet|no\s+network|black\s+screen|unable|outage|down\b|jam|lag|"
    r"restart\w*.{0,30}automatically|not\s+(?:booting|connecting|responding|loading)|issue|problem|broken",
    re.I,
)


def detect_category(text: str) -> str:
    lower = text.lower()
    for name, pattern in _CATEGORY_PATTERNS:
        if re.search(pattern, lower):
            return name
    return "other"


def has_symptom_cue(text: str) -> bool:
    return bool(_SYMPTOM_CUES.search(text))


def symptom_clause(text: str) -> Optional[str]:
    """Pick the sentence(s) that describe the problem, dropping greetings and fix chatter."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n", text) if s.strip()]
    picked = [s for s in sentences if has_symptom_cue(s) or detect_category(s) != "other"]
    # Drop sentences that only describe attempted fixes
    picked = [s for s in picked if not re.match(r"^(?:i\s+)?(?:already|just|also)?\s*(?:tried|restarted|rebooted|cleared)", s, re.I)]
    if not picked:
        return None
    clause = " ".join(picked)
    clause = re.sub(r"^(?:hi|hello|hey)[,!\s]+", "", clause, flags=re.I).strip()
    return clause or None


# --------------------------------------------------------------------------- #
# Fixes already tried (canonical ids so we can reliably skip them later)
# --------------------------------------------------------------------------- #
FIX_LABELS: Dict[str, str] = {
    "restart_vpn_app": "Restarted VPN app",
    "restart_outlook": "Restarted Outlook",
    "clear_outlook_cache": "Cleared Outlook cache",
    "clear_cache": "Cleared cache",
    "reboot_device": "Rebooted device",
    "power_hold": "Held power button",
    "smc_reset": "SMC reset",
    "toggle_wifi": "Toggled Wi-Fi off/on",
    "forget_network": "Forgot and rejoined the network",
    "restart_app": "Restarted the application",
    "reinstall_app": "Reinstalled the application",
    "update_software": "Updated software",
    "restart_printer": "Power-cycled the printer",
    "check_cables": "Checked cables",
    "readd_printer": "Removed or re-added the printer",
}

_FIX_PATTERNS: List[Tuple[str, str]] = [
    ("restart_vpn_app", r"(?:restart|reconnect|relaunch|reopen|reset)\w*\s+(?:the\s+|my\s+)?vpn(?:\s+(?:app|client|connection))?"),
    ("clear_outlook_cache", r"(?:clear|delet|purg|flush)\w*\s+(?:the\s+|my\s+)?outlook\s+cache"),
    ("restart_outlook", r"(?:restart|relaunch|reopen|clos)\w*\s+(?:the\s+|my\s+)?outlook"),
    ("clear_cache", r"(?:clear|delet|flush)\w*\s+(?:the\s+|my\s+|browser\s+)?cache"),
    ("power_hold", r"(?:held|hold\w*|press\w*(?:\s+and\s+hold\w*)?)\s+(?:down\s+)?(?:the\s+)?power(?:\s+button)?(?:\s+for\s+(\d+)\s*(?:s\b|sec\w*))?"),
    ("smc_reset", r"\bsmc\b(?:\s+reset)?|\bnvram\b|\bpram\b"),
    ("toggle_wifi", r"(?:toggl|turn|switch)\w*\s+(?:the\s+|my\s+)?wi-?fi\s*(?:off|on)?|reconnect\w*\s+to\s+(?:the\s+)?wi-?fi"),
    ("forget_network", r"(?:forg[eo]\w*(?:\s+and\s+rejoin\w*)?|remov\w*)\s+(?:(?:the|my)\s+)?(?:wi-?fi\s+)?network\b"),
    ("reinstall_app", r"re-?install\w*"),
    ("update_software", r"(?:updat|upgrad)(?:ed|ing)\s+(?:the\s+|my\s+)?(?:\w+\s+)?(?:app|client|driver|software|os|windows|macos)"),
    ("update_software", r"\binstall(?:ed|ing)\s+(?:(?:a|an|the)\s+)?(?:latest\s+)?(?:vpn\s+)?update\b"),
    ("restart_printer", r"(?:restart|power[- ]cycl|reboot)\w*\s+(?:the\s+|my\s+)?printer"),
    ("check_cables", r"check\w*\s+(?:the\s+|all\s+)?(?:cables?|connections?|cords?)"),
    ("restart_app", r"\b(?:restart\w*|relaunch\w*|reopen\w*|quit(?:ting)?)\s+(?:the\s+|my\s+)?(?:app|application|program)\b"),
    ("readd_printer", r"\b(?:re-?add(?:ed|ing)|removed)\s+(?:(?:the|my)\s+)?printer\b"),
]
_GENERIC_REBOOT = re.compile(
    r"\b(?:re-?boot(?:ed|ing)?|restart(?:ed|ing)?|power[- ]cycl(?:ed|ing)?|turn(?:ed|ing)?\s+(?:it|my\s+\w+)\s+off\s+and\s+(?:back\s+)?on)\b"
    r"(?!\s+(?:the\s+|my\s+)?(?:vpn|outlook|printer|app|application|router|wi-?fi|itself|automatically|randomly|after|every|on\s+its\s+own))",
    re.I,
)
_FIX_NEGATION = re.compile(
    r"(?:haven'?t|have\s+not|hasn'?t|didn'?t|did\s+not|not\s+yet|never|without|should\s+i|can\s+i|do\s+i\s+need\s+to|"
    r"how\s+(?:do|can)\s+i|want\s+to|going\s+to|will|shall|please)\s+(?:\w+\s+){0,2}$",
    re.I,
)
_REBOOT_CONTEXT = re.compile(
    r"\b(?:i|we|already|tried|just|also|then|and|have|did|'ve|ve)\s+(?:already\s+|also\s+|just\s+|tried\s+(?:to\s+)?)?$",
    re.I,
)
_REBOOT_AFTER = re.compile(r"\s*(?:already|twice|again|several\s+times|\d+\s+times|it\b|my\b|the\s+(?:laptop|machine|computer|pc|device|system))", re.I)
_SYMPTOM_BEFORE_REBOOT = re.compile(r"(?:getting|gets|keeps?|being|randomly|automatically)\s*$", re.I)


def _fix_label(fix_id: str, match: Optional[re.Match] = None) -> str:
    label = FIX_LABELS[fix_id]
    if fix_id == "power_hold" and match is not None and match.lastindex:
        seconds = match.group(1)
        if seconds:
            label = f"{label} ({seconds}s)"
    return label


def extract_fixes(text: str) -> List[Tuple[str, str]]:
    """Return [(fix_id, label)] for fixes the user says they already tried."""
    fixes: List[Tuple[str, str]] = []
    seen: set = set()
    consumed: List[Tuple[int, int]] = []
    lower = text.lower()

    def overlaps(s: int, e: int) -> bool:
        return any(s < ce and cs < e for cs, ce in consumed)

    for sentence_match in re.finditer(r"[^.!?;\n]+[.!?;]?", lower):
        sentence = sentence_match.group(0)
        if "?" in sentence:
            continue
        offset = sentence_match.start()
        for fix_id, pattern in _FIX_PATTERNS:
            for m in re.finditer(pattern, sentence):
                abs_s, abs_e = offset + m.start(), offset + m.end()
                if overlaps(abs_s, abs_e) or _FIX_NEGATION.search(sentence[: m.start()][-40:]):
                    continue
                consumed.append((abs_s, abs_e))
                if fix_id not in seen:
                    seen.add(fix_id)
                    fixes.append((fix_id, _fix_label(fix_id, m)))
        for m in _GENERIC_REBOOT.finditer(sentence):
            abs_s, abs_e = offset + m.start(), offset + m.end()
            before = sentence[: m.start()]
            if overlaps(abs_s, abs_e) or _FIX_NEGATION.search(before[-40:]):
                continue
            after = sentence[m.end():]
            tried_cue = _REBOOT_CONTEXT.search(before[-30:]) or _REBOOT_AFTER.match(after)
            if _SYMPTOM_BEFORE_REBOOT.search(before) or not tried_cue:
                continue
            consumed.append((abs_s, abs_e))
            if "reboot_device" not in seen:
                seen.add("reboot_device")
                fixes.append(("reboot_device", FIX_LABELS["reboot_device"]))
    return fixes


def canonical_fix(text: str) -> Optional[Tuple[str, str]]:
    """Map a free-text fix (e.g. from an LLM) to (id, label) if it is a known fix."""
    lower = text.lower().strip()
    for fix_id, pattern in _FIX_PATTERNS:
        m = re.search(pattern, lower)
        if m:
            return fix_id, _fix_label(fix_id, m)
    if re.search(r"re-?boot|restart|power[- ]cycl|off and (?:back )?on", lower):
        return "reboot_device", FIX_LABELS["reboot_device"]
    return None


# --------------------------------------------------------------------------- #
# Urgency / impact / location / identifiers
# --------------------------------------------------------------------------- #
_DEADLINE = re.compile(
    r"\burgent(?:ly)?\b|\basap\b|\bimmediately\b|\bdemo\b|\bdeadline\b|\bpresentation\b|\bclient\b|"
    r"\bboard\s+meeting\b|\bright\s+now\b|\b(?:by|before)\s+\d{1,2}(?::\d\d)?\s*(?:am|pm)\b",
    re.I,
)
_CALM = re.compile(r"not\s+(?:that\s+)?urgent|no\s+rush|isn'?t\s+urgent|no\s+longer\s+urgent|can\s+wait|low\s+priority", re.I)
_ORG_WIDE = re.compile(
    r"\beveryone\b|\ball\s+(?:users|employees|staff)\b|\b(?:whole|entire)\s+(?:team|office|floor|company|building)\b|"
    r"\boffice[- ]wide\b|\boutage\b|\bmultiple\s+(?:users|people)\b|\b(?:\d{2,}|several|many)\s+(?:users|people|employees|colleagues)\b|"
    r"\bproduction\s+(?:is\s+)?down\b",
    re.I,
)
_IMPACT_NOTE = re.compile(
    r"(?:before|for|by|ahead of)\s+(?:an?\s+|the\s+|my\s+)?(?:\w+\s+){0,3}?(?:demo|meeting|presentation|deadline)"
    r"(?:\s+at\s+\d{1,2}(?::\d\d)?\s*(?:am|pm))?",
    re.I,
)
_LOCATION = re.compile(r"\b(floor\s*\d+|\d+(?:st|nd|rd|th)\s+floor|(?:building|bldg|block|tower)\s*[a-z0-9]+)\b", re.I)

_ASSET_RE = re.compile(r"\b((?:LT|DT|PH|PR|MN)-\d{4})\b", re.I)
_EMP_RE = re.compile(r"\b(EMP-\d{4})\b", re.I)
_TICKET_RE = re.compile(r"\b(INC-\d{4,6})\b", re.I)


def detect_signals(text: str) -> Dict[str, Optional[bool]]:
    """deadline/org_wide are True when asserted, False when explicitly retracted, None if silent."""
    signals: Dict[str, Optional[bool]] = {"deadline": None, "org_wide": None}
    if _CALM.search(text):
        signals["deadline"] = False
    elif _DEADLINE.search(text):
        signals["deadline"] = True
    if _ORG_WIDE.search(text):
        signals["org_wide"] = True
    return signals


def detect_impact_note(text: str) -> Optional[str]:
    m = _IMPACT_NOTE.search(text)
    if m:
        return m.group(0).strip()
    if re.search(r"\burgent|asap\b", text, re.I):
        return "marked urgent by the user"
    return None


def detect_location(text: str) -> Optional[str]:
    m = _LOCATION.search(text)
    return m.group(1).strip().title() if m else None


def find_asset_tag(text: str) -> Optional[str]:
    m = _ASSET_RE.search(text)
    return m.group(1).upper() if m else None


def find_employee_id(text: str) -> Optional[str]:
    m = _EMP_RE.search(text)
    return m.group(1).upper() if m else None


def find_ticket_id(text: str) -> Optional[str]:
    m = _TICKET_RE.search(text)
    return m.group(1).upper() if m else None


# --------------------------------------------------------------------------- #
# Scope, replies, corrections
# --------------------------------------------------------------------------- #
_OUT_OF_SCOPE = re.compile(
    r"sick\s+leaves?|casual\s+leaves?|leave\s+balance|leaves?\s+(?:left|remaining|balance)|\bpto\b|vacation|\bholiday|"
    r"payroll|salary|payslip|reimbursement|cafeteria|canteen|parking|air[- ]?conditioning|\bac\b|promotion|"
    r"\bhr\b|weather|joke|recipe|stock\s+price|cricket|movie",
    re.I,
)
_CORRECTION_CUE = re.compile(
    r"\bcorrection\b|\bactually\b|\bsorry\b|\bmy\s+mistake\b|\bi\s+meant\b|\bnot\s+(?:a\s+)?(?:mac|windows|linux|vpn|wi-?fi)\b|"
    r"\binstead\b|\bwait\b|\bno,?\s+(?:it'?s|it\s+is|that'?s)\b|\bchange\b",
    re.I,
)

_CONFIRM = re.compile(
    r"^(?:yes|yep|yeah|yup|y|ok|okay|sure|confirm(?:ed)?|go\s+ahead|create(?:\s+it)?|proceed|please\s+(?:do|create|proceed)|"
    r"raise(?:\s+it)?|do\s+it|looks\s+good|that'?s\s+correct)\b",
    re.I,
)
_CANCEL = re.compile(
    r"^(?:no|nope|nah|n|cancel|stop|don'?t|do\s+not|not\s+now|never\s*mind|forget\s+it|abort|no\s+thanks?)\W*(?:thanks?|please)?\W*$",
    re.I,
)
_RETRY = re.compile(r"\b(?:retry|try\s+again|re-?run|run\s+(?:it|them|the\s+(?:checks?|diagnostics?))\s+again)\b", re.I)
_THANKS = re.compile(r"^(?:thanks?|thank\s+you|thx|bye|goodbye|cheers|great,?\s+thanks?|that'?s\s+all)\b", re.I)


def has_it_signal(text: str) -> bool:
    model, dtype, _ = detect_device(text)
    return bool(
        detect_category(text) != "other"
        or has_symptom_cue(text)
        or model
        or dtype
        or detect_os(text)
        or find_asset_tag(text)
    )


def is_out_of_scope(text: str) -> bool:
    return bool(_OUT_OF_SCOPE.search(text)) and not has_it_signal(text)


def has_correction_cue(text: str) -> bool:
    return bool(_CORRECTION_CUE.search(text))


def classify_reply(text: str) -> str:
    """Classify a reply made while a ticket summary is pending."""
    cleaned = text.strip()
    if _CANCEL.match(cleaned):
        return "cancel"
    if _CONFIRM.match(cleaned) and not re.search(r"\b(?:but|except|change|instead|actually|however)\b", cleaned, re.I):
        return "confirm"
    if _RETRY.search(cleaned):
        return "retry"
    return "other"


def is_thanks(text: str) -> bool:
    return bool(_THANKS.match(text.strip()))


_ORDINALS = {"first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1, "third": 2, "3rd": 2, "three": 2, "3": 2}


def resolve_choice(text: str, candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Resolve 'the second one', '2', 'the iphone', 'laptop' against candidate assets."""
    lower = text.lower()
    for token in re.findall(r"[a-z0-9]+", lower):
        if token in _ORDINALS and _ORDINALS[token] < len(candidates):
            return candidates[_ORDINALS[token]]
    tag = find_asset_tag(text)
    if tag:
        for cand in candidates:
            if cand["asset_tag"] == tag:
                return cand
    matches = []
    for cand in candidates:
        words = set(re.findall(r"[a-z0-9]+", f"{cand['model']} {cand['type']} {cand['os']}".lower()))
        if words & set(re.findall(r"[a-z0-9]+", lower)) - {"a", "the", "my", "it", "is", "one", "on", "mac"}:
            matches.append(cand)
    return matches[0] if len(matches) == 1 else None


_TICKET_FOLLOWUP = re.compile(
    r"\b(?:when|how\s+long|how\s+soon|what\s+time)\b.*\b(?:resolv|fix|sorted|solved|ready|done|look(?:ed)?\s+at|get\s+back|ticket)|"
    r"\b(?:eta|sla)\b|\bany\s+update\b|\bwhat(?:'s|\s+is)\s+the\s+status\b",
    re.I,
)


def is_ticket_followup(text: str) -> bool:
    """A question about the ticket just created (resolution time / status), not a new IT problem."""
    return bool(_TICKET_FOLLOWUP.search(text)) and detect_category(text) == "other"
