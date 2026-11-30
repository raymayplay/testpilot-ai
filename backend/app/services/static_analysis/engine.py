"""Static analysis orchestration.

Pipeline::

    validate size ─► parse ─┬─► native AST rules ──┐
                            ├─► complexity metrics ─┤
                            ├─► Ruff   (thread) ────┼─► merge/dedupe ─► score ─► report
                            └─► Pylint (thread) ────┘

* In-process analysers need a valid AST; external tools run concurrently.
* Pylint is skipped for unparsable files (it only re-reports the syntax
  error); Ruff still runs because its error-tolerant parser can report
  several syntax errors at once.
* Findings with the same ``(canonical_rule, line)`` are merged. The native
  finding is kept as primary (consistent severity and wording) and every
  agreeing tool is listed in ``detected_by``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.exceptions import SourceTooLargeError
from app.core.logging import get_logger
from app.schemas.analysis import (
    AnalysisSummary,
    Category,
    Finding,
    Severity,
    StaticAnalysisReport,
    StaticAnalysisRequest,
    ToolStatus,
)
from app.services.static_analysis.ast_rules import AstRuleAnalyzer, RuleContext
from app.services.static_analysis.base import AnalyzerResult
from app.services.static_analysis.complexity import ComplexityAnalyzer, ComplexityThresholds
from app.services.static_analysis.pylint_runner import PylintAnalyzer
from app.services.static_analysis.ruff_runner import RuffAnalyzer
from app.services.static_analysis.rules import NATIVE_AUTHORITATIVE
from app.services.static_analysis.suppressions import apply_suppressions
from app.services.static_analysis.syntax import parse_source

logger = get_logger(__name__)

# Score penalty per finding. Transparent and easy to reason about; documented
# in docs/static-analysis.md. A single critical issue caps the grade at B.
SEVERITY_PENALTY: dict[Severity, float] = {
    Severity.CRITICAL: 25.0,
    Severity.HIGH: 10.0,
    Severity.MEDIUM: 4.0,
    Severity.LOW: 1.0,
    Severity.INFO: 0.0,
}
_GRADE_BOUNDARIES: tuple[tuple[float, str], ...] = (
    (90.0, "A"),
    (80.0, "B"),
    (70.0, "C"),
    (60.0, "D"),
    (0.0, "F"),
)


def _span(finding: Finding) -> tuple[int, int]:
    return finding.line, max(finding.end_line or finding.line, finding.line)


def _spans_overlap(a: Finding, b: Finding) -> bool:
    a_start, a_end = _span(a)
    b_start, b_end = _span(b)
    return a_start <= b_end and b_start <= a_end


def _find_equivalent(candidates: list[Finding], finding: Finding) -> Finding | None:
    """An already-merged finding describing the same defect, if any.

    Exact ``(canonical_rule, line)`` matches always merge. Otherwise findings
    with the same canonical rule from *different* tools merge when their source
    spans overlap. Tools anchor differently (Pylint puts a duplicate dict key on
    the ``{`` line, TestPilot on the key itself), and a tool's own findings
    are never merged with each other.
    """
    overlap: Finding | None = None
    for existing in candidates:
        if existing.line == finding.line:
            return existing
        if (
            overlap is None
            and not set(finding.detected_by) & set(existing.detected_by)
            and _spans_overlap(existing, finding)
        ):
            overlap = existing
    return overlap


def merge_findings(groups: Iterable[Iterable[Finding]]) -> list[Finding]:
    """Merge equivalent findings across analysers.

    ``groups`` must be ordered by precedence: the first finding seen for a
    defect becomes the primary record, and later equivalents only add their
    tool to ``detected_by`` (and a suggestion if the primary has none).
    """
    by_rule: dict[str, list[Finding]] = {}
    for group in groups:
        for finding in group:
            candidates = by_rule.setdefault(finding.canonical_rule, [])
            existing = _find_equivalent(candidates, finding)
            if existing is None:
                candidates.append(finding.model_copy(deep=True))
                continue
            for tool in finding.detected_by:
                if tool not in existing.detected_by:
                    existing.detected_by.append(tool)
            if existing.suggestion is None and finding.suggestion:
                existing.suggestion = finding.suggestion
    merged = [f for findings in by_rule.values() for f in findings]
    return sorted(merged, key=lambda f: (f.severity.rank, f.line, f.column, f.rule_id))


def quality_score(findings: Iterable[Finding]) -> float:
    """100 minus severity-weighted penalties, floored at 0."""
    penalty = sum(SEVERITY_PENALTY[f.severity] for f in findings)
    return round(max(0.0, 100.0 - penalty), 1)


def grade_for(score: float) -> str:
    """Letter grade A-F for a quality score."""
    return next(grade for boundary, grade in _GRADE_BOUNDARIES if score >= boundary)


def drop_unconfirmed_external(
    findings: list[Finding], native_source: str = "testpilot-ast"
) -> tuple[list[Finding], int]:
    """Remove external-only findings for rules where the native rule is authoritative."""
    kept = [
        f
        for f in findings
        if f.canonical_rule not in NATIVE_AUTHORITATIVE or native_source in f.detected_by
    ]
    return kept, len(findings) - len(kept)


def summarize(findings: list[Finding], suppressed: int = 0, overridden: int = 0) -> AnalysisSummary:
    """Aggregate counts by severity and category and compute the score."""
    by_severity = dict.fromkeys(Severity, 0)
    by_category = dict.fromkeys(Category, 0)
    for finding in findings:
        by_severity[finding.severity] += 1
        by_category[finding.category] += 1
    score = quality_score(findings)
    return AnalysisSummary(
        total_findings=len(findings),
        by_severity=by_severity,
        by_category=by_category,
        quality_score=score,
        grade=grade_for(score),
        suppressed_findings=suppressed,
        overridden_external_findings=overridden,
    )


class StaticAnalysisService:
    """Facade that runs the full static analysis pipeline for one file."""

    def __init__(
        self,
        settings: Settings,
        *,
        ast_analyzer: AstRuleAnalyzer | None = None,
        complexity_analyzer: ComplexityAnalyzer | None = None,
        ruff_analyzer: RuffAnalyzer | None = None,
        pylint_analyzer: PylintAnalyzer | None = None,
    ) -> None:
        self._settings = settings
        self._ast = ast_analyzer or AstRuleAnalyzer()
        self._complexity = complexity_analyzer or ComplexityAnalyzer(
            ComplexityThresholds(
                complexity_medium=settings.complexity_medium_threshold,
                complexity_high=settings.complexity_high_threshold,
                max_arguments=settings.max_function_args,
                max_nesting=settings.max_nesting_depth,
                max_statements=settings.max_function_statements,
            )
        )
        self._ruff = ruff_analyzer or RuffAnalyzer(
            select=settings.ruff_select,
            ignore=settings.ruff_ignore,
            timeout=settings.tool_timeout_seconds,
        )
        self._pylint = pylint_analyzer or PylintAnalyzer(
            disable=settings.pylint_disable, timeout=settings.tool_timeout_seconds
        )

    def tool_availability(self) -> dict[str, bool]:
        """Which external analysers can run on this host."""
        return {"ruff": self._ruff.available, "pylint": self._pylint.available}

    def _validate_size(self, source: str) -> None:
        size = len(source.encode("utf-8"))
        if size > self._settings.max_source_bytes:
            raise SourceTooLargeError(
                f"Source is {size} bytes; the limit is {self._settings.max_source_bytes} bytes."
            )

    def _resolve(self, override: bool | None, default: bool) -> bool:
        return default if override is None else override

    def analyze(self, request: StaticAnalysisRequest) -> StaticAnalysisReport:
        """Run every enabled analyser and build the report."""
        source, filename = request.source_code, request.filename
        self._validate_size(source)
        run_ruff = self._resolve(request.options.enable_ruff, self._settings.enable_ruff)
        run_pylint = self._resolve(request.options.enable_pylint, self._settings.enable_pylint)

        parsed = parse_source(source, filename)
        results: list[AnalyzerResult] = [parsed.result]

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="tp-analyser") as pool:
            ruff_future: Future[AnalyzerResult] | None = (
                pool.submit(self._ruff.analyze, source, filename) if run_ruff else None
            )
            pylint_future: Future[AnalyzerResult] | None = (
                pool.submit(self._pylint.analyze, source, filename)
                if run_pylint and parsed.ok
                else None
            )

            # In-process analysers run on this thread while tools execute.
            if parsed.tree is not None:
                results.append(self._ast.analyze(parsed.tree, RuleContext(filename, source)))
            metrics, complexity_result = self._complexity.analyze(parsed.tree, source)
            if parsed.tree is not None:
                results.append(complexity_result)

            results.append(self._collect(ruff_future, "ruff", "disabled for this request"))
            results.append(
                self._collect(
                    pylint_future,
                    "pylint",
                    "disabled for this request" if not run_pylint else "skipped: syntax error",
                )
            )

        findings = merge_findings(r.findings for r in results)
        overridden = 0
        ast_ok = any(r.name == self._ast.name and r.status is ToolStatus.OK for r in results)
        if ast_ok:
            findings, overridden = drop_unconfirmed_external(findings, self._ast.name)
        suppressed: list[Finding] = []
        if request.options.respect_suppressions:
            findings, suppressed = apply_suppressions(findings, source)
        logger.info(
            "Analysed %s (%d bytes): %d findings",
            filename,
            len(source.encode("utf-8")),
            len(findings),
        )
        return StaticAnalysisReport(
            analysis_id=str(uuid.uuid4()),
            filename=filename,
            created_at=datetime.now(UTC),
            syntax_valid=parsed.ok,
            summary=summarize(findings, suppressed=len(suppressed), overridden=overridden),
            findings=findings,
            metrics=metrics,
            tools=[r.to_tool_run() for r in results],
        )

    @staticmethod
    def _collect(
        future: Future[AnalyzerResult] | None, name: str, skip_reason: str
    ) -> AnalyzerResult:
        if future is None:
            return AnalyzerResult(name=name, status=ToolStatus.SKIPPED, detail=skip_reason)
        return future.result()
