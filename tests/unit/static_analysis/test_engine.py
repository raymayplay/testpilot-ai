"""Tests for the analysis engine: merging, scoring and orchestration."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.exceptions import SourceTooLargeError
from app.schemas.analysis import (
    AnalysisOptions,
    Category,
    Finding,
    Severity,
    StaticAnalysisRequest,
    ToolStatus,
)
from app.services.static_analysis.base import AnalyzerResult
from app.services.static_analysis.engine import (
    StaticAnalysisService,
    grade_for,
    merge_findings,
    quality_score,
    summarize,
)


def _finding(canonical: str, line: int, tool: str, severity: Severity = Severity.LOW) -> Finding:
    return Finding(
        rule_id=f"{tool}-{canonical}",
        canonical_rule=canonical,
        message=f"{canonical} from {tool}",
        severity=severity,
        category=Category.LOGIC,
        line=line,
        source=tool,
        detected_by=[tool],
    )


class FakeTool:
    """Stand-in for Ruff/Pylint that records calls."""

    def __init__(self, name: str, findings: list[Finding] | None = None) -> None:
        self.name = name
        self.available = True
        self.calls = 0
        self._findings = findings or []

    def analyze(self, source: str, filename: str) -> AnalyzerResult:
        self.calls += 1
        return AnalyzerResult(name=self.name, findings=list(self._findings))


def _service(settings: Settings, ruff: FakeTool, pylint: FakeTool) -> StaticAnalysisService:
    return StaticAnalysisService(settings, ruff_analyzer=ruff, pylint_analyzer=pylint)  # type: ignore[arg-type]


def test_merge_keeps_primary_and_unions_detectors() -> None:
    native = _finding("unused-import", 1, "testpilot-ast")
    ruff = _finding("unused-import", 1, "ruff").model_copy(update={"suggestion": "remove it"})
    other_line = _finding("unused-import", 2, "ruff")
    merged = merge_findings([[native], [ruff, other_line]])
    assert len(merged) == 2
    assert merged[0].source == "testpilot-ast"
    assert merged[0].detected_by == ["testpilot-ast", "ruff"]
    assert merged[0].suggestion == "remove it"


def test_merge_does_not_mutate_inputs() -> None:
    native = _finding("x", 1, "a")
    merge_findings([[native], [_finding("x", 1, "b")]])
    assert native.detected_by == ["a"]


def test_merge_sorts_by_severity_then_line() -> None:
    merged = merge_findings(
        [[_finding("a", 5, "t"), _finding("b", 1, "t", Severity.HIGH), _finding("c", 2, "t")]]
    )
    assert [f.canonical_rule for f in merged] == ["b", "c", "a"]


@pytest.mark.parametrize(
    ("score", "grade"), [(100, "A"), (90, "A"), (89.9, "B"), (75, "C"), (60, "D"), (0, "F")]
)
def test_grade_boundaries(score: float, grade: str) -> None:
    assert grade_for(score) == grade


def test_quality_score_is_floored_at_zero() -> None:
    findings = [_finding("x", i, "t", Severity.CRITICAL) for i in range(10)]
    assert quality_score(findings) == 0.0


def test_summarize_counts_every_severity_and_category() -> None:
    summary = summarize([_finding("x", 1, "t", Severity.HIGH), _finding("y", 2, "t")])
    assert summary.total_findings == 2
    assert summary.by_severity[Severity.HIGH] == 1
    assert summary.by_severity[Severity.CRITICAL] == 0
    assert set(summary.by_category) == set(Category)
    assert summary.quality_score == 89.0
    assert summary.grade == "B"


def test_analyze_merges_external_tool_findings(settings: Settings) -> None:
    ruff = FakeTool("ruff", [_finding("unused-import", 1, "ruff")])
    pylint = FakeTool("pylint", [_finding("unused-import", 1, "pylint")])
    report = _service(settings, ruff, pylint).analyze(
        StaticAnalysisRequest(filename="a.py", source_code="import os\n")
    )
    [finding] = report.findings
    assert finding.rule_id == "TP101"
    assert finding.detected_by == ["testpilot-ast", "ruff", "pylint"]
    assert report.syntax_valid
    assert {t.name for t in report.tools} >= {"testpilot-ast", "ruff", "pylint"}


def test_pylint_skipped_on_syntax_error(settings: Settings) -> None:
    ruff, pylint = FakeTool("ruff"), FakeTool("pylint")
    report = _service(settings, ruff, pylint).analyze(
        StaticAnalysisRequest(filename="a.py", source_code="def f(:\n")
    )
    assert not report.syntax_valid
    assert pylint.calls == 0
    assert ruff.calls == 1
    tools = {t.name: t for t in report.tools}
    assert tools["pylint"].status is ToolStatus.SKIPPED
    assert tools["pylint"].detail == "skipped: syntax error"
    assert report.summary.by_severity[Severity.CRITICAL] == 1


def test_request_options_override_settings(settings: Settings) -> None:
    ruff, pylint = FakeTool("ruff"), FakeTool("pylint")
    _service(settings, ruff, pylint).analyze(
        StaticAnalysisRequest(
            filename="a.py",
            source_code="x = 1\n",
            options=AnalysisOptions(enable_ruff=False, enable_pylint=False),
        )
    )
    assert ruff.calls == pylint.calls == 0


def test_settings_can_disable_tools() -> None:
    settings = Settings(_env_file=None, enable_ruff=False, enable_pylint=False)
    ruff, pylint = FakeTool("ruff"), FakeTool("pylint")
    _service(settings, ruff, pylint).analyze(StaticAnalysisRequest(source_code="x = 1\n"))
    assert ruff.calls == pylint.calls == 0


def test_source_size_limit_enforced() -> None:
    settings = Settings(_env_file=None, max_source_bytes=10)
    service = _service(settings, FakeTool("ruff"), FakeTool("pylint"))
    with pytest.raises(SourceTooLargeError):
        service.analyze(StaticAnalysisRequest(source_code="x = 1  # long enough\n"))


def test_size_limit_counts_bytes_not_characters() -> None:
    settings = Settings(_env_file=None, max_source_bytes=12)
    service = _service(settings, FakeTool("ruff"), FakeTool("pylint"))
    with pytest.raises(SourceTooLargeError):
        service.analyze(StaticAnalysisRequest(source_code="s = '€€€'\n"))  # 10 chars, 16 bytes


def test_settings_reject_inverted_complexity_thresholds() -> None:
    with pytest.raises(ValueError, match="complexity_high_threshold"):
        Settings(_env_file=None, complexity_medium_threshold=20, complexity_high_threshold=10)


def test_merge_by_overlapping_span_across_tools() -> None:
    """Pylint anchors a duplicate key on the '{' line; TestPilot on the key itself."""
    native = _finding("duplicate-dict-key", 35, "testpilot-ast")
    pylint = _finding("duplicate-dict-key", 32, "pylint").model_copy(update={"end_line": 36})
    merged = merge_findings([[native], [pylint]])
    assert len(merged) == 1
    assert merged[0].detected_by == ["testpilot-ast", "pylint"]


def test_same_tool_findings_never_merge_by_overlap() -> None:
    outer = _finding("x", 1, "ruff").model_copy(update={"end_line": 10})
    inner = _finding("x", 5, "ruff")
    assert len(merge_findings([[outer, inner]])) == 2


def test_native_authoritative_rules_drop_unconfirmed_external() -> None:
    from app.services.static_analysis.engine import drop_unconfirmed_external  # noqa: PLC0415

    ruff_only = _finding("hardcoded-secret", 1, "ruff")
    confirmed = _finding("hardcoded-secret", 2, "testpilot-ast")
    other = _finding("ruff:B904", 3, "ruff")
    kept, dropped = drop_unconfirmed_external([ruff_only, confirmed, other])
    assert kept == [confirmed, other]
    assert dropped == 1


def test_overridden_count_is_reported(settings: Settings) -> None:
    ruff = FakeTool("ruff", [_finding("hardcoded-secret", 1, "ruff")])
    report = _service(settings, ruff, FakeTool("pylint")).analyze(
        StaticAnalysisRequest(source_code='TOKEN_URL = "https://x/token"\n')
    )
    assert report.findings == []
    assert report.summary.overridden_external_findings == 1
