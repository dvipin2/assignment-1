"""Triage policy: deterministic business rules (no LLM here, so results are testable).

- which details are still missing for a category
- which diagnostic checks to run
- which self-help fix to suggest next (never one already tried)
- P1-P4 priority with human-readable reasons
"""
from __future__ import annotations

from typing import Optional

from .state import TriageState


class TriagePolicy:
    def __init__(self, rules: dict, fixes: dict):
        self.rules = rules
        self.fixes = fixes

    # ------------------------------------------------------------ slots
    def category_label(self, category: Optional[str]) -> str:
        return self.rules["categories"].get(category, {}).get("label", category or "unknown")

    def missing_slots(self, state: TriageState) -> list[str]:
        if not state.issue_category:
            return ["issue"]
        missing = []
        for slot in self.rules["categories"][state.issue_category]["required"]:
            if slot == "os" and not state.device.os:
                missing.append("os")
            elif slot == "location" and not state.location:
                missing.append("location")
        return missing

    def checks_for(self, state: TriageState) -> list[str]:
        return list(self.rules["categories"][state.issue_category]["checks"])

    # ------------------------------------------------------------ fix memory
    def match_fix_ids(self, category: Optional[str], tried_text: str) -> list[str]:
        """Map a user's tried-fix wording to knowledge-base fix ids."""
        text = tried_text.lower()
        ids = []
        for fix in self.fixes.get(category or "", []):
            if any(all(word in text for word in group) for group in fix["match"]):
                ids.append(fix["id"])
        return ids

    def next_fix(self, state: TriageState) -> Optional[dict]:
        """First applicable fix for this category/OS that the user has NOT tried."""
        for fix in self.fixes.get(state.issue_category or "", []):
            if fix["id"] in state.tried_fix_ids:
                continue
            if "os" in fix and state.device.os not in fix["os"]:
                continue
            return fix
        return None

    def fix_text(self, category: Optional[str], fix_id: Optional[str]) -> Optional[str]:
        for fix in self.fixes.get(category or "", []):
            if fix["id"] == fix_id:
                return fix["text"]
        return None

    # ------------------------------------------------------------ priority
    def compute_priority(self, state: TriageState) -> tuple[str, list[str]]:
        """score = impact + urgency bonus + multi-user bonus, then mapped to P1-P4.

        impact: blocked=3, severe=2, degraded=1, minor=0 (user's words override the category default)
        bands:  >=4 -> P1, 2-3 -> P2, 1 -> P3, 0 -> P4
        """
        cat_rules = self.rules["categories"][state.issue_category]
        impact = state.impact or cat_rules["base_impact"]
        score = self.rules["impact_score"][impact]
        if state.impact:
            reasons = [f"impact: {impact} (you said '{state.impact_reason}')"]
        else:
            reasons = [f"impact: {impact} (default for {self.category_label(state.issue_category)})"]
        if state.urgency_high:
            score += self.rules["urgency_bonus"]
            reasons.append(f"time-critical ('{state.urgency_reason}')")
        if state.multi_user:
            score += self.rules["multi_user_bonus"]
            reasons.append("affects more than one person")
        for threshold, label in self.rules["priority_bands"]:
            if score >= threshold:
                return label, reasons
        return "P4", reasons
