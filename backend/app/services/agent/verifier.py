"""Deterministic verification of AI-generated claims.

LLMs hallucinate line numbers and code. Every claim is checked against the
actual source before it reaches a user:

1. **Range.** The claimed line must exist.
2. **Grounding.** The claimed ``evidence`` must occur verbatim (ignoring
   whitespace and copied ``12 | `` line-number prefixes) near the claimed
   line. If it occurs elsewhere, the claim is *re-anchored* to the real
   line, a common LLM off-by-N error. If it occurs nowhere, the claim is
   **rejected**.
3. **Corroboration.** If an independent static finding of a compatible
   category overlaps the grounded location, the claim is **corroborated**;
   otherwise it is only **plausible**.

Confidence is then calibrated: rejected claims get 0, plausible claims are
capped and corroborated claims get a floor, so the model's self-reported
confidence cannot outrank evidence.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.schemas.agent import AIFindingClaim, VerificationStatus, VerifiedAIFinding
from app.schemas.analysis import Category
from app.services.agent.context import ReviewContext

_WHITESPACE = re.compile(r"\s+")
_LINE_PREFIX = re.compile(r"^\s*\d+\s*[|:]\s?")
_MIN_EVIDENCE_CHARS = 4
_SEARCH_WINDOW = 3
_MIN_JOINED_EVIDENCE_CHARS = 8  # stricter: joined matching spans lines, so guard short text
_MAX_JOINED_LINES = 12
_PLAUSIBLE_CAP = 0.6
_CORROBORATED_FLOOR = 0.75

# Static categories that support a claim of the given category.
_COMPATIBLE: dict[Category, frozenset[Category]] = {
    Category.LOGIC: frozenset({Category.LOGIC, Category.SUSPICIOUS, Category.UNUSED_CODE}),
    Category.SECURITY: frozenset({Category.SECURITY}),
    Category.SUSPICIOUS: frozenset({Category.SUSPICIOUS, Category.LOGIC}),
    Category.UNUSED_CODE: frozenset({Category.UNUSED_CODE}),
    Category.COMPLEXITY: frozenset({Category.COMPLEXITY}),
    Category.SYNTAX: frozenset({Category.SYNTAX}),
    Category.STYLE: frozenset({Category.STYLE}),
}


def normalise(text: str) -> str:
    """Collapse whitespace for robust comparison."""
    return _WHITESPACE.sub(" ", text).strip()


def evidence_lines(evidence: str) -> list[str]:
    """Normalised, non-empty evidence lines with copied line-number prefixes removed."""
    cleaned = (normalise(_LINE_PREFIX.sub("", line)) for line in evidence.splitlines())
    return [line for line in cleaned if line]


class ClaimVerifier:
    """Verifies claims against one :class:`ReviewContext`."""

    def __init__(self, ctx: ReviewContext, window: int = _SEARCH_WINDOW) -> None:
        self._ctx = ctx
        self._window = window
        self._norm_lines = [normalise(line) for line in ctx.lines]

    def _matches_at(self, start: int, wanted: list[str]) -> bool:
        """Whether evidence lines match source lines starting at 1-based ``start``."""
        if start - 1 + len(wanted) > len(self._norm_lines):
            return False
        return all(
            piece in self._norm_lines[start - 1 + offset] for offset, piece in enumerate(wanted)
        )

    def _joined_match_at(self, start: int, joined: str) -> bool:
        """Whether ``joined`` occurs in the source when lines are joined, *beginning* on ``start``.

        Models often collapse multi-line code onto one line (``except: pass`` for
        ``except:`` + ``pass``). Line breaks are treated as whitespace.
        """
        first = self._norm_lines[start - 1]
        if not first:
            return False
        window = " ".join(
            line for line in self._norm_lines[start - 1 : start - 1 + _MAX_JOINED_LINES] if line
        )
        index = window.find(joined)
        return 0 <= index < len(first)

    def _candidates(self, lines: range, wanted: list[str], joined: str | None) -> list[int]:
        exact = [n for n in lines if self._matches_at(n, wanted)]
        if exact or joined is None:
            return exact
        return [n for n in lines if self._joined_match_at(n, joined)]

    def locate(self, claim_line: int, evidence: str) -> tuple[int | None, list[str]]:
        """Find where ``evidence`` occurs, preferring lines near ``claim_line``.

        Line-by-line matching is tried first. If it fails, the evidence is matched
        against consecutive source lines joined together.
        """
        wanted = evidence_lines(evidence)
        if not wanted or sum(len(w) for w in wanted) < _MIN_EVIDENCE_CHARS:
            return None, ["evidence is empty or too short to verify"]
        joined = " ".join(wanted)
        joined_or_none = joined if len(joined) >= _MIN_JOINED_EVIDENCE_CHARS else None
        lo = max(1, claim_line - self._window)
        hi = min(len(self._norm_lines), claim_line + self._window)
        nearby = self._candidates(range(lo, hi + 1), wanted, joined_or_none)
        if nearby:
            best = min(nearby, key=lambda n: abs(n - claim_line))
            return best, [f"evidence found at line {best}"]
        anywhere = self._candidates(range(1, len(self._norm_lines) + 1), wanted, joined_or_none)
        if anywhere:
            best = min(anywhere, key=lambda n: abs(n - claim_line))
            return best, [f"evidence found at line {best}; claimed line {claim_line} corrected"]
        return None, ["evidence does not occur in the source (possible hallucination)"]

    def corroborate(self, start: int, end: int, category: Category) -> list[str]:
        """Static rule IDs of compatible findings overlapping ``start..end`` (±1 line)."""
        accepted = _COMPATIBLE.get(category, frozenset({category}))
        hits: list[str] = []
        for finding in self._ctx.report.findings:
            f_end = finding.end_line or finding.line
            overlaps = finding.line <= end + 1 and start - 1 <= f_end
            if overlaps and finding.category in accepted and finding.rule_id not in hits:
                hits.append(finding.rule_id)
        return hits

    def verify(self, claim: AIFindingClaim) -> VerifiedAIFinding:
        """Return the verdict for a single claim."""
        if claim.line > self._ctx.line_count:
            return VerifiedAIFinding(
                claim=claim,
                status=VerificationStatus.REJECTED,
                reasons=[
                    f"line {claim.line} is beyond the end of the file ({self._ctx.line_count})"
                ],
                calibrated_confidence=0.0,
            )
        line, reasons = self.locate(claim.line, claim.evidence)
        if line is None:
            return VerifiedAIFinding(
                claim=claim,
                status=VerificationStatus.REJECTED,
                reasons=reasons,
                calibrated_confidence=0.0,
            )
        span = max(len(evidence_lines(claim.evidence)), 1)
        end = max(line + span - 1, (claim.end_line or claim.line) + (line - claim.line))
        rules = self.corroborate(line, end, claim.category)
        if rules:
            reasons.append(f"corroborated by static analysis: {', '.join(rules)}")
            status = VerificationStatus.CORROBORATED
            confidence = max(claim.confidence, _CORROBORATED_FLOOR)
        else:
            reasons.append("no independent static finding at this location")
            status = VerificationStatus.PLAUSIBLE
            confidence = min(claim.confidence, _PLAUSIBLE_CAP)
        return VerifiedAIFinding(
            claim=claim,
            status=status,
            verified_line=line,
            corroborating_rules=rules,
            reasons=reasons,
            calibrated_confidence=round(confidence, 2),
        )

    def verify_all(self, claims: Iterable[AIFindingClaim]) -> list[VerifiedAIFinding]:
        """Verify, de-duplicate (same line + category) and rank claims."""
        best: dict[tuple[object, ...], VerifiedAIFinding] = {}
        for index, claim in enumerate(claims):
            verified = self.verify(claim)
            # Grounded claims about the same spot and category are duplicates; keep the
            # most confident. Rejected claims are all kept for the audit trail.
            key: tuple[object, ...] = (
                (verified.verified_line, claim.category)
                if verified.verified_line is not None
                else ("rejected", index)
            )
            current = best.get(key)
            if current is None or verified.calibrated_confidence > current.calibrated_confidence:
                best[key] = verified
        order = {
            VerificationStatus.CORROBORATED: 0,
            VerificationStatus.PLAUSIBLE: 1,
            VerificationStatus.REJECTED: 2,
        }
        return sorted(
            best.values(),
            key=lambda v: (
                order[v.status],
                v.claim.severity.rank,
                -v.calibrated_confidence,
                v.verified_line or v.claim.line,
            ),
        )
