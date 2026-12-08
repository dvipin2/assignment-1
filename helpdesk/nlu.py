"""Natural-language understanding: turns one user message into intents + slot values.

RuleExtractor is deterministic (regex/keyword based) so tests are reproducible
and no API key is needed. llm_nlu.GroqExtractor offers the same interface using an LLM.
Neither extractor changes the dialogue state; the dialogue manager does that.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

MAX_INPUT_CHARS = 1000


def preprocess(text: Optional[str]) -> str:
    """Normalise raw input: strip, collapse whitespace, unify dashes/quotes, cap length."""
    if not text:
        return ""
    text = text.replace("—", " - ").replace("–", " - ")
    text = text.replace("’", "'").replace("‘", "'")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_INPUT_CHARS]


@dataclass
class NLUResult:
    # dialogue acts
    greeting: bool = False
    confirm: bool = False
    deny: bool = False
    resolved: bool = False
    reset: bool = False
    correction_cue: bool = False
    tried_that: bool = False          # "tried that already" -> refers to our last suggestion
    out_of_scope: bool = False
    oos_topic: Optional[str] = None
    ticket_ref: Optional[str] = None  # "INC-1001" -> ticket status lookup

    # slots
    category: Optional[str] = None
    symptom: Optional[str] = None
    os: Optional[str] = None
    os_version: Optional[str] = None
    unsupported_os: Optional[str] = None
    device_type: Optional[str] = None
    model: Optional[str] = None
    asset_tag: Optional[str] = None
    location: Optional[str] = None
    urgency_high: Optional[bool] = None
    urgency_reason: Optional[str] = None
    impact: Optional[str] = None
    impact_reason: Optional[str] = None
    multi_user: Optional[bool] = None
    tried_fixes: list[str] = field(default_factory=list)

    source: str = "rules"

    def has_slots(self) -> bool:
        return any([
            self.category, self.os, self.unsupported_os, self.device_type, self.model,
            self.asset_tag, self.location, self.urgency_high is not None, self.impact,
            self.multi_user, self.tried_fixes,
        ])


# ---------------------------------------------------------------- patterns
CATEGORY_PATTERNS: list[tuple[str, str]] = [  # order matters: first match wins
    ("boot", r"\b(won'?t|doesn'?t|does not|will not|not) (boot|turn on|power on|start up)\b|\bblack screen\b|\bno power\b"),
    ("vpn", r"\bvpn\b|\bglobalprotect\b|\banyconnect\b"),
    ("wifi", r"\bwi-?fi\b|\bwireless\b|\bwlan\b|\binternet (keeps )?(dropp|disconnect)"),
    ("email", r"\boutlook\b|\be-?mail\b|\bmailbox\b|\bcalendars?\b"),
    ("printer", r"\bprint(er|ers|ing)?\b|\bpaper jam\b"),
    ("app_crash", r"\bcrash(es|ed|ing)?\b|\bkeeps closing\b|\bnot responding\b|\bwon'?t open\b"),
    ("performance", r"\bslow\b|\bsluggish\b|\blagg?ing\b|\bfreez(es|ing)\b|\bhangs\b|\btakes forever\b"),
]

OS_NEGATION = re.compile(
    r"\b(?:not|isn'?t|is not|instead of|rather than)\s+(?:a\s+|an\s+|on\s+|my\s+|the\s+)?"
    r"(?:macbook|mac\s?os|macos|mac|imac|windows(?:\s+\d+)?|linux|ubuntu)\b",
    re.I,
)
OS_PATTERNS: list[tuple[str, str]] = [
    ("Windows", r"\bwindows(?:\s+(?P<v>\d{1,2}|xp|vista))?\b|\bwin\s?(?P<v2>10|11|7|8)\b"),
    ("macOS", r"\bmac\s?os(?:\s+(?P<v>\d{2}|sonoma|ventura|sequoia))?\b|\bos\s?x\b|\bmac(?:book|s)?\b|\bimac\b"),
    ("Linux", r"\b(?:linux|ubuntu|fedora|debian|rhel|red\s?hat)(?:\s+(?P<v>\d{2}\.\d{2}))?\b"),
]
MODEL_PATTERN = re.compile(
    r"\b(macbook\s+(?:pro|air)(?:\s+1[3-6])?|macbook|imac|thinkpad(?:\s+[a-z]\d{1,3})?|"
    r"dell\s+(?:xps|latitude)(?:\s+\d{2,4})?|surface\s+(?:pro|laptop)(?:\s+\d)?|hp\s+elitebook(?:\s+\d{3,4})?)\b",
    re.I,
)
SPECIAL_CASE = {"macbook": "MacBook", "imac": "iMac", "thinkpad": "ThinkPad", "xps": "XPS", "hp": "HP", "elitebook": "EliteBook"}
MODEL_IMPLIES_OS = {"macbook": "macOS", "imac": "macOS", "surface": "Windows"}
DEVICE_TYPE_PATTERN = re.compile(r"\b(laptop|notebook|desktop|workstation|pc)\b", re.I)
ASSET_TAG = re.compile(r"\b(LT|DT)-?(\d{4})\b", re.I)
TICKET_REF = re.compile(r"\bINC-?(\d{4,})\b", re.I)
LOCATION = re.compile(r"\bfloor\s*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th)\s+floor\b", re.I)

URGENT = re.compile(
    r"\b(urgent(?:ly)?|asap|immediately|right now|deadline|client demo|demo|presentation|"
    r"release today|(?:meeting|call) in \d+|before \d{1,2}(?::\d{2})?\s*(?:am|pm)?|by \d{1,2}\s*(?:am|pm)|today)\b",
    re.I,
)
NOT_URGENT = re.compile(r"\b(not urgent|no rush|whenever|low priority)\b", re.I)
IMPACT_PATTERNS: list[tuple[str, str]] = [  # order matters: minor phrases first
    ("minor", r"\b(slightly|minor|cosmetic|now and then|occasionally|(doesn'?t|does not) (really )?(stop|block)|not a big deal)\b"),
    ("blocked", r"\b(can'?t|cannot|unable to) (do any |)work\b|\bblock(ing|ed|s)\b|\bcompletely\b|\bnot working at all\b|\bis down\b|\bdead\b"),
    ("severe", r"\bevery \d+\s*(min|minute|minutes|mins|sec|seconds)\b|\bevery few minutes\b|\bconstantly\b|\ball the time\b"),
]
MULTI_USER = re.compile(r"\b(whole team|entire team|everyone|all of us|entire floor|multiple users|my team)\b", re.I)

GREETING = re.compile(r"^(hi|hello|hey|good (morning|afternoon|evening))\b[\s!.,]*$", re.I)
CONFIRM = re.compile(r"^(yes|y|yeah|yep|sure|ok|okay|go ahead|please do|confirm(ed)?|raise it|do it|correct)\b", re.I)
DENY = re.compile(r"^(no|n|nope|don'?t|do not|cancel|not now|stop)\b", re.I)
RESOLVED = re.compile(r"\b(that (fixed|solved) it|it'?s (working|fixed) now|works now|working now|problem solved|never ?mind)\b", re.I)
RESET = re.compile(r"^(start over|reset|restart (the )?conversation|new issue)\b", re.I)
CORRECTION = re.compile(r"\b(actually|correction|sorry|i meant|my mistake|instead)\b", re.I)
TRIED_THAT = re.compile(r"\b(tried that|tried it|already tried (that|it|this)|did that already|done that)\b", re.I)

FIX_VERB = (r"(?:restart|reboot|reinstall|clear|reset|toggl|updat|switch|remov|re-?add|disabl|enabl|unplug|"
            r"replug|reconnect|ran\b|run\b|check|hold|held|power[- ]cycl|logged out|signed out|delet|repair|"
            r"turn(?:ed)? (?:it |wi-?fi )?off|flush|forgot|forget)")
FIX_TRIGGER = re.compile(r"\b(?:already\s+tried|tried|already)\b\s*", re.I)
FIX_VERB_START = re.compile(rf"^(?:(?:i|i've|i have|also|and)\s+)*({FIX_VERB})", re.I)
FIX_SPLIT = re.compile(r",\s*(?:and\s+)?|\s+and\s+|\s+then\s+", re.I)
FIX_CUT = re.compile(r"\s+(?:but|which|still|so)\s+|\s+and it\s+|\s+-\s+", re.I)
FILLER = {"", "it", "that", "this", "everything", "nothing", "all", "both"}


SYMPTOM_NOISE = re.compile(
    r"^(?:hi|hello|hey)\b[\s,!.-]*|"                                         # greeting prefix
    r",?\s*\b(?:on|with|using) (?:my|a|the) (?:\w+ ){0,2}(?:mac|macbook|imac|windows|linux|ubuntu)\b(?: \w+)?|"  # device/OS phrase
    r",?\s*\basset tag\s+\w+-?\d+|"                                          # asset tag
    r"^(?:sorry|actually|urgent)[\s,!.-]+",
    re.I,
)


def _first_sentence_with(pattern: str, text: str) -> str:
    """The sentence that mentions the problem, without greetings/device phrases (stored separately)."""
    sentence = text
    for sent in re.split(r"(?<=[.!?])\s+", text):
        if re.search(pattern, sent, re.I):
            sentence = sent
            break
    cleaned = SYMPTOM_NOISE.sub("", sentence).strip(" .,-")
    cleaned = SYMPTOM_NOISE.sub("", cleaned).strip(" .,-")
    return (cleaned[:1].upper() + cleaned[1:])[:200] if cleaned else sentence[:200]


def extract_tried_fixes(text: str) -> list[str]:
    """Find troubleshooting steps the user says they already did, in their own words."""
    fixes: list[str] = []
    for sent in re.split(r"[.!?;]+", text):
        sent = sent.strip()
        if not sent:
            continue
        trig = FIX_TRIGGER.search(sent)
        if trig:
            span, keep_all = sent[trig.end():], True
        else:
            # sentence (or clause) that starts with a fix verb: "Switched USB ports once, ..."
            clause_hits = [c for c in re.split(r",\s*", sent) if FIX_VERB_START.match(c.strip())]
            if not clause_hits:
                continue
            span, keep_all = sent[sent.find(clause_hits[0]):], False
        span = FIX_CUT.split(span)[0]
        for piece in FIX_SPLIT.split(span):
            piece = re.sub(r"^(?:i|i've|i have|also|and|the)\s+", "", piece.strip(" ,"), flags=re.I).strip()
            if piece.lower() in FILLER or piece.lower().startswith("to "):
                continue
            if not keep_all and not FIX_VERB_START.match(piece):
                break
            if piece.lower() not in (f.lower() for f in fixes):
                fixes.append(piece)
    return fixes


class RuleExtractor:
    """Keyword/regex NLU. parse() never raises."""

    def __init__(self, rules: dict):
        self.rules = rules

    def parse(self, text: str, state=None) -> NLUResult:  # state unused, kept for interface parity
        r = NLUResult()
        low = text.lower()

        r.greeting = bool(GREETING.match(text))
        r.confirm = bool(CONFIRM.match(text))
        r.deny = bool(DENY.match(text)) and not r.confirm
        r.resolved = bool(RESOLVED.search(text))
        r.reset = bool(RESET.match(text))
        r.correction_cue = bool(CORRECTION.search(text))
        r.tried_that = bool(TRIED_THAT.search(text))

        if m := TICKET_REF.search(text):
            r.ticket_ref = f"INC-{m.group(1)}"
        if m := ASSET_TAG.search(text):
            r.asset_tag = f"{m.group(1).upper()}-{m.group(2)}"

        for cat, pat in CATEGORY_PATTERNS:
            if re.search(pat, text, re.I):
                r.category = cat
                r.symptom = _first_sentence_with(pat, text)
                break

        self._extract_device(text, r)

        if m := LOCATION.search(text):
            r.location = f"floor {m.group(1) or m.group(2)}"
        if NOT_URGENT.search(text):
            r.urgency_high = False
        elif m := URGENT.search(text):
            r.urgency_high, r.urgency_reason = True, m.group(0)
        for level, pat in IMPACT_PATTERNS:
            if m := re.search(pat, text, re.I):
                r.impact, r.impact_reason = level, m.group(0)
                break
        if MULTI_USER.search(text):
            r.multi_user = True

        if not r.tried_that:
            r.tried_fixes = extract_tried_fixes(text)

        for topic, terms in self.rules.get("out_of_scope_topics", {}).items():
            if any(re.search(rf"\b{re.escape(t)}\b", low) for t in terms):
                r.out_of_scope, r.oos_topic = True, topic
                break
        return r

    @staticmethod
    def _extract_device(text: str, r: NLUResult) -> None:
        cleaned = OS_NEGATION.sub(" ", text)  # "Windows, not Mac" -> only Windows counts
        best = None  # (position, os, version) - the LAST mention wins ("from mac to windows")
        for os_name, pat in OS_PATTERNS:
            for m in re.finditer(pat, cleaned, re.I):
                version = next((v for v in m.groupdict().values() if v), None)
                if best is None or m.start() > best[0]:
                    best = (m.start(), os_name, version)
        if best:
            _, os_name, version = best
            if version and version.lower() in ("xp", "vista", "7", "8") and os_name == "Windows":
                r.unsupported_os = f"Windows {version.upper() if version.isalpha() else version}"
            else:
                r.os, r.os_version = os_name, (version.title() if version and version.isalpha() else version)

        if m := MODEL_PATTERN.search(cleaned):
            model = " ".join(SPECIAL_CASE.get(w.lower(), w.upper() if re.fullmatch(r"[a-z]\d+", w, re.I) else w.capitalize())
                             for w in m.group(1).split())
            r.model = model
            for key, implied in MODEL_IMPLIES_OS.items():
                if key in model.lower() and not r.os and not r.unsupported_os:
                    r.os = implied
            if any(k in model.lower() for k in ("macbook", "thinkpad", "xps", "latitude", "elitebook", "surface laptop")):
                r.device_type = "laptop"
        if m := DEVICE_TYPE_PATTERN.search(cleaned):
            word = m.group(1).lower()
            r.device_type = "laptop" if word in ("laptop", "notebook") else "desktop"
