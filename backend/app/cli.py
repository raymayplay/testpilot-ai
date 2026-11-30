"""Command-line interface for running static analysis without the API.

Usage::

    testpilot-analyze examples/buggy_inventory.py
    testpilot-analyze examples/buggy_inventory.py --json > report.json
    testpilot-analyze file.py --no-pylint --fail-on high   # CI quality gate
    testpilot-analyze file.py --agent                      # + local-LLM agentic review

Exit codes: 0 = success, 1 = findings at or above ``--fail-on``, 2 = usage/input error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import TestPilotError
from app.schemas.agent import AgentReviewReport, AgentReviewRequest
from app.schemas.analysis import (
    AnalysisOptions,
    Severity,
    StaticAnalysisReport,
)
from app.services.agent.service import AgentReviewService
from app.services.llm import build_provider
from app.services.static_analysis.engine import StaticAnalysisService

EXIT_OK, EXIT_FINDINGS, EXIT_ERROR = 0, 1, 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="testpilot-analyze", description="TestPilot AI static analysis"
    )
    parser.add_argument("path", type=Path, help="Python file to analyse")
    parser.add_argument("--json", action="store_true", help="print the full JSON report")
    parser.add_argument("--no-ruff", action="store_true", help="disable Ruff")
    parser.add_argument("--no-pylint", action="store_true", help="disable Pylint")
    parser.add_argument(
        "--agent", action="store_true", help="also run the agentic review with the local LLM"
    )
    parser.add_argument("--max-steps", type=int, default=None, help="agent step budget")
    parser.add_argument(
        "--fail-on",
        choices=[s.value for s in Severity],
        default=None,
        help="exit with code 1 if any finding is at or above this severity",
    )
    return parser


def render_text(report: StaticAnalysisReport) -> str:
    """Human-readable summary of a report."""
    s = report.summary
    lines = [
        f"TestPilot AI — {report.filename}",
        f"Quality score: {s.quality_score}/100 (grade {s.grade}) · "
        f"{s.total_findings} findings · syntax {'valid' if report.syntax_valid else 'INVALID'}",
        "",
    ]
    for f in report.findings:
        tools = ",".join(f.detected_by)
        lines.append(
            f"  {f.line:>4}:{f.column:<3} {f.severity.value.upper():<8} {f.rule_id:<8} "
            f"{f.message}  [{tools}]"
        )
    lines.append("")
    lines.append("Tools: " + ", ".join(f"{t.name}={t.status.value}" for t in report.tools))
    return "\n".join(lines)


def render_agent(review: AgentReviewReport) -> str:
    """Human-readable AI review section."""
    s = review.summary
    lines = [
        "",
        f"AI review — {review.provider or 'disabled'}:{review.model or '-'} · status "
        f"{review.status.value}" + (f" ({review.status_detail})" if review.status_detail else ""),
        f"{s.ai_findings} claims: {s.corroborated} corroborated, {s.plausible} plausible, "
        f"{s.rejected} rejected · {s.steps} steps, {s.tool_calls} tool calls",
    ]
    if review.ai_summary:
        lines.append(f"Summary: {review.ai_summary}")
    for f in review.ai_findings:
        line = f.verified_line or f.claim.line
        lines.append(
            f"  {line:>4}  {f.status.value.upper():<12} {f.claim.severity.value.upper():<8} "
            f"{f.claim.title}  (confidence {f.calibrated_confidence:.2f})"
        )
    lines.append(review.disclaimer)
    return "\n".join(lines)


def _run(
    args: argparse.Namespace, settings: Settings, request: AgentReviewRequest
) -> tuple[str, StaticAnalysisReport]:
    """Return the text to print and the static report (used by ``--fail-on``)."""
    static = StaticAnalysisService(settings)
    if not args.agent:
        report = static.analyze(request)
        return (report.model_dump_json(indent=2) if args.json else render_text(report)), report
    review = AgentReviewService(settings, static, build_provider(settings)).review(request)
    if args.json:
        return review.model_dump_json(indent=2), review.static_report
    return render_text(review.static_report) + "\n" + render_agent(review), review.static_report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    try:
        source = args.path.read_text(encoding="utf-8")
        request = AgentReviewRequest(
            filename=args.path.name,
            source_code=source,
            max_steps=args.max_steps,
            options=AnalysisOptions(
                enable_ruff=False if args.no_ruff else None,
                enable_pylint=False if args.no_pylint else None,
            ),
        )
        output, report = _run(args, get_settings(), request)
    except (OSError, UnicodeDecodeError, ValidationError, TestPilotError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    print(output)

    if args.fail_on:
        # The gate uses deterministic static findings only; AI claims are advisory.
        threshold = Severity(args.fail_on).rank
        if any(f.severity.rank <= threshold for f in report.findings):
            return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
