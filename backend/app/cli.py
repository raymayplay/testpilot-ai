"""Command-line interface for running static analysis without the API.

Usage::

    testpilot-analyze examples/buggy_inventory.py
    testpilot-analyze examples/buggy_inventory.py --json > report.json
    testpilot-analyze file.py --no-pylint --fail-on high   # CI quality gate

Exit codes: 0 = success, 1 = findings at or above ``--fail-on``, 2 = usage/input error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.exceptions import TestPilotError
from app.schemas.analysis import (
    AnalysisOptions,
    Severity,
    StaticAnalysisReport,
    StaticAnalysisRequest,
)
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


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    try:
        source = args.path.read_text(encoding="utf-8")
        request = StaticAnalysisRequest(
            filename=args.path.name,
            source_code=source,
            options=AnalysisOptions(
                enable_ruff=False if args.no_ruff else None,
                enable_pylint=False if args.no_pylint else None,
            ),
        )
        report = StaticAnalysisService(get_settings()).analyze(request)
    except (OSError, UnicodeDecodeError, ValidationError, TestPilotError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    print(report.model_dump_json(indent=2) if args.json else render_text(report))

    if args.fail_on:
        threshold = Severity(args.fail_on).rank
        if any(f.severity.rank <= threshold for f in report.findings):
            return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
