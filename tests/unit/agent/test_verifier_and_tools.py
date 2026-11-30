"""Tests for the claim verifier and the agent's read-only tools."""

from __future__ import annotations

import pytest

from app.schemas.agent import AIFindingClaim, VerificationStatus
from app.schemas.analysis import Category
from app.services.agent.context import ReviewContext
from app.services.agent.tools import MAX_READ_LINES, ToolError, ToolRegistry
from app.services.agent.verifier import ClaimVerifier, evidence_lines
from tests.support.scripted_llm import claim
from tests.unit.agent.conftest import build_context


def _claim(**kw) -> AIFindingClaim:
    data = claim(kw.pop("line", 8), kw.pop("evidence", "return total / len(values)"))
    data.update(kw)
    return AIFindingClaim.model_validate(data)


# --------------------------------------------------------------------------- #
# Verifier
# --------------------------------------------------------------------------- #
def test_grounded_claim_without_static_support_is_plausible(ctx: ReviewContext) -> None:
    result = ClaimVerifier(ctx).verify(_claim(confidence=0.95))
    assert result.status is VerificationStatus.PLAUSIBLE
    assert result.verified_line == 8
    assert result.calibrated_confidence == 0.6  # capped: no independent evidence


def test_claim_backed_by_static_rule_is_corroborated(ctx: ReviewContext) -> None:
    result = ClaimVerifier(ctx).verify(
        _claim(line=25, evidence="self.items.remove(item)", confidence=0.4)
    )
    assert result.status is VerificationStatus.CORROBORATED
    assert "TP216" in result.corroborating_rules
    assert result.calibrated_confidence == 0.75  # floor for corroborated claims


def test_hallucinated_evidence_is_rejected(ctx: ReviewContext) -> None:
    result = ClaimVerifier(ctx).verify(_claim(evidence="os.remove(user_path)"))
    assert result.status is VerificationStatus.REJECTED
    assert result.calibrated_confidence == 0.0
    assert "hallucination" in result.reasons[0]


def test_line_beyond_file_is_rejected(ctx: ReviewContext) -> None:
    result = ClaimVerifier(ctx).verify(_claim(line=999))
    assert result.status is VerificationStatus.REJECTED
    assert "beyond the end" in result.reasons[0]


def test_wrong_line_number_is_corrected(ctx: ReviewContext) -> None:
    result = ClaimVerifier(ctx).verify(_claim(line=1, evidence="for i in range(len(items) + 1):"))
    assert result.status is not VerificationStatus.REJECTED
    assert result.verified_line == 12
    assert "corrected" in result.reasons[0]


def test_evidence_with_copied_line_numbers_and_spacing(ctx: ReviewContext) -> None:
    evidence = "12 | for  i in range(len(items) + 1):\n13 |     if items[i] == wanted:"
    result = ClaimVerifier(ctx).verify(_claim(line=12, evidence=evidence))
    assert result.verified_line == 12
    assert evidence_lines(evidence)[0] == "for i in range(len(items) + 1):"


def test_too_short_evidence_is_rejected(ctx: ReviewContext) -> None:
    assert ClaimVerifier(ctx).verify(_claim(evidence="i")).status is VerificationStatus.REJECTED


def test_verify_all_deduplicates_and_ranks(ctx: ReviewContext) -> None:
    claims = [
        _claim(line=8, confidence=0.3, title="Division by zero"),
        _claim(line=8, confidence=0.5, title="ZeroDivisionError on empty list"),
        _claim(line=25, evidence="self.items.remove(item)", title="Mutation during iteration"),
        _claim(evidence="does_not_exist()", title="Ghost"),
        _claim(evidence="also_missing()", title="Ghost 2"),
    ]
    results = ClaimVerifier(ctx).verify_all(claims)
    assert [r.status for r in results] == [
        VerificationStatus.CORROBORATED,
        VerificationStatus.PLAUSIBLE,
        VerificationStatus.REJECTED,
        VerificationStatus.REJECTED,
    ]
    assert results[1].claim.title == "ZeroDivisionError on empty list"  # higher confidence kept


def test_claim_normalises_model_vocabulary() -> None:
    c = _claim(severity="High", category="BUG")
    assert (c.severity.value, c.category.value) == ("high", "logic")


def test_claim_rejects_unknown_category() -> None:
    with pytest.raises(ValueError, match="category"):
        _claim(category="vibes")


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


def test_static_findings_tool(registry: ToolRegistry, ctx: ReviewContext) -> None:
    out = registry.execute("get_static_findings", {"min_severity": "high"}, ctx)
    assert "TP216" in out


def test_list_and_get_function(registry: ToolRegistry, ctx: ReviewContext) -> None:
    assert "Cart.remove_cheap" in registry.execute("list_functions", {}, ctx)
    source = registry.execute("get_function", {"name": "remove_cheap"}, ctx)
    assert "22 |" in source
    assert "self.items.remove(item)" in source


def test_get_function_unknown_lists_known(registry: ToolRegistry, ctx: ReviewContext) -> None:
    with pytest.raises(ToolError, match="Known functions: average"):
        registry.execute("get_function", {"name": "nope"}, ctx)


def test_get_function_ambiguous() -> None:
    source = (
        "class A:\n    def f(self):\n        pass\n\n\nclass B:\n    def f(self):\n        pass\n"
    )
    with pytest.raises(ToolError, match="ambiguous"):
        ToolRegistry().execute("get_function", {"name": "f"}, build_context(source))


def test_read_lines_clamps_span(registry: ToolRegistry) -> None:
    big = build_context("x = 1\n" * 400)
    out = registry.execute("read_lines", {"start": 1, "end": 400}, big)
    assert len(out.splitlines()) == MAX_READ_LINES
    with pytest.raises(ToolError, match="beyond the end"):
        registry.execute("read_lines", {"start": 500, "end": 501}, big)


def test_search_is_literal_not_regex(registry: ToolRegistry, ctx: ReviewContext) -> None:
    assert "No lines" in registry.execute("search_code", {"text": "(a+)+$"}, ctx)
    assert "12 |" in registry.execute("search_code", {"text": "len(items) + 1"}, ctx)


def test_find_usages(registry: ToolRegistry, ctx: ReviewContext) -> None:
    out = registry.execute("find_usages", {"name": "total"}, ctx)
    assert "line 5 (write)" in out
    assert "line 8 (read)" in out


def test_find_usages_rejects_non_identifier(registry: ToolRegistry, ctx: ReviewContext) -> None:
    with pytest.raises(ToolError, match="invalid arguments"):
        registry.execute("find_usages", {"name": "a.b; rm -rf"}, ctx)


def test_check_claim_tool(registry: ToolRegistry, ctx: ReviewContext) -> None:
    grounded = registry.execute(
        "check_claim", {"line": 25, "evidence": "self.items.remove(item)"}, ctx
    )
    assert grounded.startswith("GROUNDED at line 25")
    assert "TP216" in grounded
    assert registry.execute("check_claim", {"line": 3, "evidence": "eval(x)"}, ctx).startswith(
        "NOT GROUNDED"
    )


def test_unknown_tool_and_extra_args(registry: ToolRegistry, ctx: ReviewContext) -> None:
    with pytest.raises(ToolError, match="unknown tool"):
        registry.execute("delete_files", {}, ctx)
    with pytest.raises(ToolError, match="invalid arguments"):
        registry.execute("list_functions", {"path": "/etc/passwd"}, ctx)


def test_tool_catalogue_lists_every_tool(registry: ToolRegistry) -> None:
    description = registry.describe()
    for name in registry.names:
        assert f"- {name}:" in description


def test_context_numbered_clamps() -> None:
    small = build_context("a = 1\nb = 2\n")
    assert small.numbered(0, 99) == "1 | a = 1\n2 | b = 2"


def test_category_default_for_check_claim(ctx: ReviewContext) -> None:
    out = ToolRegistry().execute(
        "check_claim",
        {"line": 8, "evidence": "return total / len(values)", "category": Category.SECURITY},
        ctx,
    )
    assert "no static corroboration" in out


# Regression: first live run with qwen2.5-coder:7b quoted the two-line
# ``except:`` / ``pass`` as ``except: pass`` and a true claim was rejected.
MULTILINE = "def f(fn):\n    try:\n        return fn()\n    except:\n        pass\n    return 0\n"


@pytest.mark.parametrize(
    ("evidence", "line"),
    [
        ("except: pass", 4),
        ("except:\n        pass", 4),
        ("try: return fn() except: pass", 2),
        ("return fn() except:", 3),
    ],
)
def test_evidence_collapsed_across_lines_is_grounded(evidence: str, line: int) -> None:
    found, _ = ClaimVerifier(build_context(MULTILINE)).locate(4, evidence)
    assert found == line


@pytest.mark.parametrize("evidence", ["except: return None", "pass return 1", "except: raise"])
def test_joined_matching_does_not_accept_fabrications(evidence: str) -> None:
    found, reasons = ClaimVerifier(build_context(MULTILINE)).locate(4, evidence)
    assert found is None
    assert "hallucination" in reasons[0]


def test_short_evidence_is_not_joined_across_lines() -> None:
    source = "a = 1\nif a:\n    pass\n"
    found, _ = ClaimVerifier(build_context(source)).locate(2, "a: pass")
    assert found is None  # 7 characters: too short to match across line breaks
