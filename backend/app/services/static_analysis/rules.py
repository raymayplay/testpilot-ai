"""Canonical rule registry.

Every finding — whether produced by TestPilot's own AST rules, Ruff or Pylint —
is mapped to a *canonical rule key*. Two findings with the same canonical key
on the same line describe the same defect and are merged by the engine, with
every reporting tool recorded in ``Finding.detected_by``. Independent
agreement between analysers is a useful confidence signal and is reused later
when verifying AI-generated claims.

This module is pure data plus lookup helpers; it has no side effects.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.analysis import Category, Severity


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """Metadata describing one canonical rule."""

    canonical: str
    severity: Severity
    category: Category
    suggestion: str | None = None


# --------------------------------------------------------------------------- #
# TestPilot native rules (TPxxx). Numbering:
#   TP0xx syntax · TP1xx unused code · TP2xx logic · TP3xx security
#   TP4xx complexity
# --------------------------------------------------------------------------- #
NATIVE_RULES: dict[str, RuleSpec] = {
    "TP001": RuleSpec(
        "syntax-error",
        Severity.CRITICAL,
        Category.SYNTAX,
        "Fix the syntax error; no other analysis is reliable until the file parses.",
    ),
    "TP101": RuleSpec(
        "unused-import",
        Severity.LOW,
        Category.UNUSED_CODE,
        "Remove the import, or add the name to __all__ if it is a deliberate re-export.",
    ),
    "TP102": RuleSpec(
        "unused-variable",
        Severity.LOW,
        Category.UNUSED_CODE,
        "Remove the assignment or prefix the name with '_' if it is intentionally unused.",
    ),
    "TP201": RuleSpec(
        "mutable-default-argument",
        Severity.MEDIUM,
        Category.LOGIC,
        "Use None as the default and create the mutable object inside the function.",
    ),
    "TP202": RuleSpec(
        "bare-except",
        Severity.MEDIUM,
        Category.LOGIC,
        "Catch specific exceptions; a bare except also swallows KeyboardInterrupt and SystemExit.",
    ),
    "TP203": RuleSpec(
        "swallowed-exception",
        Severity.MEDIUM,
        Category.LOGIC,
        "Handle, log or re-raise the exception instead of silently discarding it.",
    ),
    "TP204": RuleSpec(
        "none-comparison",
        Severity.LOW,
        Category.LOGIC,
        "Compare with None using 'is' / 'is not'; '==' can be overridden by __eq__.",
    ),
    "TP205": RuleSpec(
        "is-literal-comparison",
        Severity.HIGH,
        Category.LOGIC,
        "Use '==' to compare values; 'is' checks identity and depends on interning.",
    ),
    "TP206": RuleSpec(
        "assert-on-tuple",
        Severity.HIGH,
        Category.LOGIC,
        "Remove the parentheses: a non-empty tuple is always truthy so the assert never fails.",
    ),
    "TP207": RuleSpec(
        "unreachable-code",
        Severity.MEDIUM,
        Category.LOGIC,
        "Remove the dead code or fix the control flow that makes it unreachable.",
    ),
    "TP208": RuleSpec(
        "self-comparison",
        Severity.MEDIUM,
        Category.LOGIC,
        "Comparing a value with itself is almost always a typo; use math.isnan() for NaN checks.",
    ),
    "TP209": RuleSpec(
        "constant-condition",
        Severity.LOW,
        Category.LOGIC,
        "The branch condition is constant, so one branch is dead code.",
    ),
    "TP210": RuleSpec(
        "duplicate-dict-key",
        Severity.MEDIUM,
        Category.LOGIC,
        "A later duplicate key silently overwrites the earlier value.",
    ),
    "TP211": RuleSpec(
        "redefined-builtin",
        Severity.LOW,
        Category.SUSPICIOUS,
        "Rename the variable; shadowing a builtin causes confusing failures later.",
    ),
    "TP212": RuleSpec(
        "control-flow-in-finally",
        Severity.HIGH,
        Category.LOGIC,
        "return/break/continue in 'finally' silently discards any in-flight exception.",
    ),
    "TP213": RuleSpec(
        "function-redefined",
        Severity.MEDIUM,
        Category.LOGIC,
        "A later definition replaces the earlier one; rename or remove the duplicate.",
    ),
    "TP214": RuleSpec(
        "inconsistent-return",
        Severity.MEDIUM,
        Category.LOGIC,
        "Some paths return a value but others fall off the end and return None implicitly; "
        "add an explicit return (or raise) on every path.",
    ),
    "TP215": RuleSpec(
        "unreachable-except-handler",
        Severity.MEDIUM,
        Category.LOGIC,
        "An earlier handler already catches this exception (a base class); "
        "move the more specific handler first.",
    ),
    "TP216": RuleSpec(
        "modified-during-iteration",
        Severity.HIGH,
        Category.LOGIC,
        "Iterate over a copy (list(items), items[:], dict(d)) or build a new collection; "
        "mutating while iterating skips elements or raises RuntimeError.",
    ),
    "TP217": RuleSpec(
        "raise-not-implemented",
        Severity.HIGH,
        Category.LOGIC,
        "Raise NotImplementedError; NotImplemented is a comparison sentinel and raising it "
        "fails with TypeError.",
    ),
    "TP301": RuleSpec(
        "eval-used",
        Severity.HIGH,
        Category.SECURITY,
        "Avoid eval(); use ast.literal_eval() for literals or explicit parsing.",
    ),
    "TP302": RuleSpec(
        "exec-used",
        Severity.HIGH,
        Category.SECURITY,
        "Avoid exec(); dynamic code execution enables code injection.",
    ),
    "TP303": RuleSpec(
        "subprocess-shell",
        Severity.HIGH,
        Category.SECURITY,
        "Pass an argument list and shell=False to avoid shell injection.",
    ),
    "TP304": RuleSpec(
        "os-system",
        Severity.HIGH,
        Category.SECURITY,
        "Use subprocess.run([...], shell=False) instead of os.system().",
    ),
    "TP305": RuleSpec(
        "unsafe-deserialization",
        Severity.HIGH,
        Category.SECURITY,
        "Never deserialize untrusted data with pickle/marshal; use JSON or yaml.safe_load().",
    ),
    "TP306": RuleSpec(
        "hardcoded-secret",
        Severity.HIGH,
        Category.SECURITY,
        "Load secrets from environment variables or a secret manager.",
    ),
    "TP401": RuleSpec(
        "high-complexity",
        Severity.MEDIUM,
        Category.COMPLEXITY,
        "Split the function into smaller functions with single responsibilities.",
    ),
    "TP402": RuleSpec(
        "too-many-arguments",
        Severity.LOW,
        Category.COMPLEXITY,
        "Group related parameters into a dataclass or configuration object.",
    ),
    "TP403": RuleSpec(
        "deep-nesting",
        Severity.LOW,
        Category.COMPLEXITY,
        "Flatten nesting with guard clauses (early return/continue) or helper functions.",
    ),
    "TP404": RuleSpec(
        "long-function",
        Severity.LOW,
        Category.COMPLEXITY,
        "Extract cohesive blocks into well-named helper functions.",
    ),
}

# --------------------------------------------------------------------------- #
# External tool code → canonical key. Codes not listed fall back to a
# tool-prefixed canonical key (e.g. 'ruff:B904') and are never merged.
# --------------------------------------------------------------------------- #
RUFF_CANONICAL: dict[str, str] = {
    "F401": "unused-import",
    "F841": "unused-variable",
    "B006": "mutable-default-argument",
    "E722": "bare-except",
    "S110": "swallowed-exception",
    "E711": "none-comparison",
    "F632": "is-literal-comparison",
    "F631": "assert-on-tuple",
    "PLR0124": "self-comparison",
    "F601": "duplicate-dict-key",
    "B012": "control-flow-in-finally",
    "F811": "function-redefined",
    "S307": "eval-used",
    "S102": "exec-used",
    "S602": "subprocess-shell",
    "S605": "os-system",
    "S301": "unsafe-deserialization",
    "S105": "hardcoded-secret",
    "S106": "hardcoded-secret",
    # External-only canonical keys (no native rule) — still merged across tools.
    "F901": "raise-not-implemented",
    "PLW1510": "subprocess-run-without-check",
    "F821": "undefined-name",
    "PLW0120": "useless-else-on-loop",
}

PYLINT_CANONICAL: dict[str, str] = {
    "syntax-error": "syntax-error",
    "unused-import": "unused-import",
    "unused-variable": "unused-variable",
    "dangerous-default-value": "mutable-default-argument",
    "bare-except": "bare-except",
    "singleton-comparison": "none-comparison",
    "literal-comparison": "is-literal-comparison",
    "assert-on-tuple": "assert-on-tuple",
    "unreachable": "unreachable-code",
    "comparison-with-itself": "self-comparison",
    "using-constant-test": "constant-condition",
    "duplicate-key": "duplicate-dict-key",
    "redefined-builtin": "redefined-builtin",
    "lost-exception": "control-flow-in-finally",
    "return-in-finally": "control-flow-in-finally",
    "function-redefined": "function-redefined",
    "eval-used": "eval-used",
    "exec-used": "exec-used",
    "inconsistent-return-statements": "inconsistent-return",
    "bad-except-order": "unreachable-except-handler",
    "modified-iterating-list": "modified-during-iteration",
    "modified-iterating-dict": "modified-during-iteration",
    "modified-iterating-set": "modified-during-iteration",
    "notimplemented-raised": "raise-not-implemented",
    "subprocess-run-check": "subprocess-run-without-check",
    "undefined-variable": "undefined-name",
    "useless-else-on-loop": "useless-else-on-loop",
}


# Canonical rules where TestPilot's native logic is deliberately more precise
# than the external equivalent (e.g. Ruff S105 matches "token" anywhere in a
# name, flagging ``TOKEN_URL = "https://..."``). When the native analyser ran
# successfully, external findings for these rules that it did not confirm are
# discarded, and the report counts them in ``overridden_external_findings``.
# ``inconsistent-return``: Pylint R1710 treats an explicit ``return None`` as a
# value, so it flags functions that always return None; the native rule uses
# control-flow analysis and knows about non-returning calls.
NATIVE_AUTHORITATIVE: frozenset[str] = frozenset({"hardcoded-secret", "inconsistent-return"})


def native_rule(rule_id: str) -> RuleSpec:
    """Look up a native rule, raising ``KeyError`` for unknown IDs."""
    return NATIVE_RULES[rule_id]


RUFF_SYNTAX_CODES: frozenset[str | None] = frozenset({None, "invalid-syntax", "E999"})


def canonical_for_ruff(code: str | None) -> str:
    """Map a Ruff code to its canonical key.

    Ruff reports parse errors with ``code: null`` (older releases),
    ``"invalid-syntax"`` (newer releases) or ``E999`` (legacy).
    """
    if code in RUFF_SYNTAX_CODES:
        return "syntax-error"
    return RUFF_CANONICAL.get(code, f"ruff:{code}")


def canonical_for_pylint(symbol: str) -> str:
    """Map a Pylint message symbol to its canonical key."""
    return PYLINT_CANONICAL.get(symbol, f"pylint:{symbol}")


_CANONICAL_SPECS: dict[str, RuleSpec] = {spec.canonical: spec for spec in NATIVE_RULES.values()}


def spec_for_canonical(canonical: str) -> RuleSpec | None:
    """Return the native spec for a canonical key, if TestPilot defines one."""
    return _CANONICAL_SPECS.get(canonical)
