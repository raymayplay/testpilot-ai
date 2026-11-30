"""Pylint integration.

Pylint needs a file on disk, so the source is written into a fresh private
temporary directory together with an *empty* rcfile passed explicitly via
``--rcfile``. This matters for security: a Pylint rcfile can contain an
``init-hook`` that executes arbitrary Python, so configuration must never be
discoverable from user-controlled locations. ``--unsafe-load-any-extension=n``
prevents loading compiled extension modules for inference.

The file is always written under the fixed module name :data:`TARGET_MODULE`
rather than the user-supplied filename. Pylint inserts the linted file's
directory into ``sys.path``; a user file called e.g. ``json.py`` could
otherwise shadow a module that Pylint imports lazily and so be *executed*
inside the analyser process. The interpreter is also started with ``-I``
(isolated mode) so the working directory is never on ``sys.path``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.schemas.analysis import Category, Finding, Severity, ToolStatus
from app.services.static_analysis._subprocess import ToolTimeoutError, run_tool
from app.services.static_analysis.base import AnalyzerResult, timed
from app.services.static_analysis.rules import canonical_for_pylint, spec_for_canonical

ANALYZER_NAME = "pylint"
logger = get_logger(__name__)

TARGET_MODULE = "tp_target_module"
_USAGE_ERROR_BIT = 32  # Pylint exit-code bitmask: 32 = usage error

_TYPE_MAP: dict[str, tuple[Severity, Category]] = {
    "fatal": (Severity.HIGH, Category.LOGIC),
    "error": (Severity.HIGH, Category.LOGIC),
    "warning": (Severity.MEDIUM, Category.SUSPICIOUS),
    "refactor": (Severity.LOW, Category.STYLE),
    "convention": (Severity.INFO, Category.STYLE),
    "info": (Severity.INFO, Category.STYLE),
}


def pylint_available() -> bool:
    """Whether Pylint is importable by the current interpreter."""
    return importlib.util.find_spec("pylint") is not None


def classify(message_type: str, symbol: str) -> tuple[Severity, Category]:
    """Severity and category for a Pylint message without a native rule."""
    severity, category = _TYPE_MAP.get(message_type, (Severity.LOW, Category.STYLE))
    if symbol.startswith("too-many-"):
        category = Category.COMPLEXITY
    return severity, category


def parse_pylint_output(payload: str) -> list[Finding]:
    """Convert Pylint ``--output-format=json2`` output into findings."""
    try:
        data: dict[str, Any] = json.loads(payload or '{"messages": []}')
    except json.JSONDecodeError as exc:
        raise ValueError(f"Pylint returned invalid JSON: {exc}") from exc
    findings: list[Finding] = []
    for message in data.get("messages", []):
        symbol: str = message.get("symbol", "unknown")
        canonical = canonical_for_pylint(symbol)
        spec = spec_for_canonical(canonical)
        severity, category = (
            (spec.severity, spec.category) if spec else classify(message.get("type", ""), symbol)
        )
        findings.append(
            Finding(
                rule_id=message.get("messageId", symbol),
                canonical_rule=canonical,
                message=f"{message.get('message', '')} ({symbol})",
                severity=severity,
                category=category,
                line=int(message.get("line") or 1),
                column=int(message.get("column") or 0),
                end_line=message.get("endLine"),
                end_column=message.get("endColumn"),
                source=ANALYZER_NAME,
                detected_by=[ANALYZER_NAME],
                suggestion=spec.suggestion if spec else None,
            )
        )
    return findings


class PylintAnalyzer:
    """Runs Pylint in an isolated temporary directory."""

    name = ANALYZER_NAME

    def __init__(
        self,
        disable: Sequence[str],
        timeout: float,
        python_executable: str = sys.executable,
    ) -> None:
        self._disable = tuple(disable)
        self._timeout = timeout
        self._python = python_executable

    @property
    def available(self) -> bool:
        """Whether Pylint can be run."""
        return pylint_available()

    def build_command(self, target: Path, rcfile: Path) -> list[str]:
        """Assemble the Pylint argument vector."""
        command = [
            self._python,
            "-I",
            "-m",
            "pylint",
            f"--rcfile={rcfile}",
            "--output-format=json2",
            "--score=n",
            "--reports=n",
            "--persistent=n",
            "--unsafe-load-any-extension=n",
            "--jobs=1",
        ]
        if self._disable:
            command.append(f"--disable={','.join(self._disable)}")
        command.append(str(target))
        return command

    def analyze(self, source: str, _filename: str) -> AnalyzerResult:
        """Run Pylint and return its findings; failures are reported, not raised.

        ``_filename`` is accepted for interface symmetry with other analysers but
        deliberately not used on disk (see module docstring).
        """
        result = AnalyzerResult(name=self.name)
        if not self.available:
            result.status = ToolStatus.UNAVAILABLE
            result.detail = "pylint is not installed"
            return result
        with timed(result), tempfile.TemporaryDirectory(prefix="tp-pylint-") as workdir:
            root = Path(workdir)
            source_dir = root / "src"
            source_dir.mkdir()
            target = source_dir / f"{TARGET_MODULE}.py"  # never the user's filename
            rcfile = root / "pylintrc"
            target.write_text(source, encoding="utf-8")
            rcfile.write_text("", encoding="utf-8")
            try:
                output = run_tool(
                    self.build_command(target, rcfile), cwd=root, timeout=self._timeout
                )
                if output.returncode & _USAGE_ERROR_BIT or not output.stdout.strip():
                    result.status = ToolStatus.FAILED
                    result.detail = output.stderr.strip()[:500] or f"exit code {output.returncode}"
                    return result
                result.findings = parse_pylint_output(output.stdout)
            except ToolTimeoutError as exc:
                result.status, result.detail = ToolStatus.TIMEOUT, str(exc)
            except (OSError, ValueError) as exc:
                logger.warning("Pylint failed: %s", exc)
                result.status, result.detail = ToolStatus.FAILED, str(exc)[:500]
        return result
