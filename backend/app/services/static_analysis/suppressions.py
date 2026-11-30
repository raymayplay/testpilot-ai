"""Inline suppression comments.

Authors already annotate intentional code for the tools they use, so
TestPilot honours all of these on the line a finding is reported on:

=====================================  ==========================================
``# testpilot: ignore``                every finding on the line
``# testpilot: ignore[TP101, TP302]``  the listed native rules
``# noqa``                             every finding on the line
``# noqa: F401, E501``                 the listed Ruff/Flake8 codes
``# pylint: disable=unused-import``    the listed Pylint symbols (``all`` = every)
=====================================  ==========================================

Codes are resolved through the canonical rule registry, so ``# noqa: F401``
also suppresses TestPilot's ``TP101`` and Pylint's ``W0611`` for the same
unused import. Comments are found with :mod:`tokenize`, so ``"# noqa"`` inside
a string literal is ignored.
"""

from __future__ import annotations

import io
import re
import tokenize
from dataclasses import dataclass, field

from app.schemas.analysis import Finding
from app.services.static_analysis.rules import (
    NATIVE_RULES,
    canonical_for_pylint,
    canonical_for_ruff,
)

_TESTPILOT = re.compile(r"testpilot:\s*ignore(?:\[([^\]]*)\])?", re.IGNORECASE)
_NOQA = re.compile(r"#\s*noqa(?::\s*([A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*))?", re.IGNORECASE)
_PYLINT = re.compile(r"pylint:\s*disable\s*=\s*([\w\-]+(?:\s*,\s*[\w\-]+)*)")


@dataclass(slots=True)
class LineSuppression:
    """What is suppressed on one line."""

    all_rules: bool = False
    canonical: set[str] = field(default_factory=set)
    codes: set[str] = field(default_factory=set)

    def matches(self, finding: Finding) -> bool:
        """Whether ``finding`` is covered by this suppression."""
        return (
            self.all_rules
            or finding.canonical_rule in self.canonical
            or finding.rule_id in self.codes
        )


def _split(codes: str) -> list[str]:
    return [c for c in re.split(r"[\s,]+", codes.strip()) if c]


def parse_comment(comment: str) -> LineSuppression | None:
    """Parse all suppression directives contained in one comment token."""
    found = False
    result = LineSuppression()
    if match := _TESTPILOT.search(comment):
        found = True
        if match.group(1) is None:
            result.all_rules = True
        for rule_id in _split(match.group(1) or ""):
            result.codes.add(rule_id.upper())
            if spec := NATIVE_RULES.get(rule_id.upper()):
                result.canonical.add(spec.canonical)
    if match := _NOQA.search(comment):
        found = True
        if match.group(1) is None:
            result.all_rules = True
        for code in _split(match.group(1) or ""):
            result.codes.add(code.upper())
            result.canonical.add(canonical_for_ruff(code.upper()))
    if match := _PYLINT.search(comment):
        found = True
        for symbol in _split(match.group(1)):
            if symbol == "all":
                result.all_rules = True
            result.codes.add(symbol)
            result.canonical.add(canonical_for_pylint(symbol))
    return result if found else None


def collect_suppressions(source: str) -> dict[int, LineSuppression]:
    """Map line number → suppression for every directive comment in ``source``.

    Unparsable sources are tokenised as far as possible: suppressions that
    precede a syntax error still apply.
    """
    lines: dict[int, LineSuppression] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and (parsed := parse_comment(token.string)):
                lines[token.start[0]] = parsed
    except (tokenize.TokenError, SyntaxError):
        pass
    return lines


def apply_suppressions(findings: list[Finding], source: str) -> tuple[list[Finding], list[Finding]]:
    """Split findings into ``(kept, suppressed)``. Syntax errors are never suppressed."""
    table = collect_suppressions(source)
    kept: list[Finding] = []
    suppressed: list[Finding] = []
    for finding in findings:
        rule = table.get(finding.line)
        if rule and finding.canonical_rule != "syntax-error" and rule.matches(finding):
            suppressed.append(finding)
        else:
            kept.append(finding)
    return kept, suppressed
