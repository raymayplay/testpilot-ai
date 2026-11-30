"""Ruff integration.

Source is streamed via **stdin** (never written to a path Ruff could resolve
relative configuration from) and ``--isolated`` makes Ruff ignore every
``pyproject.toml``/``ruff.toml``, so behaviour is fully determined by
TestPilot's settings.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.schemas.analysis import Category, Finding, Severity, ToolStatus
from app.services.static_analysis._subprocess import ToolTimeoutError, run_tool
from app.services.static_analysis.base import AnalyzerResult, timed
from app.services.static_analysis.rules import canonical_for_ruff, spec_for_canonical

ANALYZER_NAME = "ruff"
logger = get_logger(__name__)

# Prefix → (severity, category) for Ruff codes without a native equivalent.
# Longest matching prefix wins.
_PREFIX_MAP: dict[str, tuple[Severity, Category]] = {
    "F82": (Severity.HIGH, Category.LOGIC),  # undefined names
    "F": (Severity.MEDIUM, Category.LOGIC),
    "E9": (Severity.CRITICAL, Category.SYNTAX),
    "E7": (Severity.LOW, Category.STYLE),
    "B": (Severity.MEDIUM, Category.LOGIC),
    "S": (Severity.MEDIUM, Category.SECURITY),
    "PLE": (Severity.HIGH, Category.LOGIC),
    "PLW": (Severity.MEDIUM, Category.SUSPICIOUS),
    "W6": (Severity.LOW, Category.SUSPICIOUS),
}
_DEFAULT_CLASSIFICATION = (Severity.LOW, Category.STYLE)


def find_ruff_binary() -> str | None:
    """Locate the Ruff executable bundled with the ``ruff`` package, or on PATH."""
    try:
        from ruff.__main__ import find_ruff_bin  # noqa: PLC0415 - optional dependency

        return str(find_ruff_bin())
    except (ImportError, FileNotFoundError):
        return shutil.which("ruff")


def classify(code: str) -> tuple[Severity, Category]:
    """Severity and category for a Ruff code without a native rule."""
    for length in range(len(code), 0, -1):
        mapped = _PREFIX_MAP.get(code[:length])
        if mapped:
            return mapped
    return _DEFAULT_CLASSIFICATION


def _record_to_finding(record: dict[str, Any]) -> Finding:
    """Convert one Ruff JSON diagnostic into a :class:`Finding`."""
    code: str | None = record.get("code")
    canonical = canonical_for_ruff(code)
    spec = spec_for_canonical(canonical)
    severity, category = (spec.severity, spec.category) if spec else classify(code or "")
    location = record.get("location") or {}
    end = record.get("end_location") or {}
    fix = record.get("fix") or {}
    message = record.get("message", "")
    if canonical == "syntax-error" and not message.lower().startswith("syntaxerror"):
        message = f"SyntaxError: {message}"
    end_column = end.get("column")
    return Finding(
        rule_id=code or "invalid-syntax",
        canonical_rule=canonical,
        message=message,
        severity=severity,
        category=category,
        line=int(location.get("row") or 1),
        column=max(int(location.get("column") or 1) - 1, 0),  # Ruff columns are 1-based
        end_line=end.get("row"),
        end_column=max(int(end_column) - 1, 0) if end_column else None,
        source=ANALYZER_NAME,
        detected_by=[ANALYZER_NAME],
        suggestion=fix.get("message") or (spec.suggestion if spec else None),
    )


def parse_ruff_output(payload: str) -> list[Finding]:
    """Convert Ruff ``--output-format=json`` output into findings."""
    try:
        records: list[dict[str, Any]] = json.loads(payload or "[]")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Ruff returned invalid JSON: {exc}") from exc
    return [_record_to_finding(record) for record in records]


class RuffAnalyzer:
    """Runs Ruff on source text supplied via stdin."""

    name = ANALYZER_NAME

    def __init__(
        self,
        select: Sequence[str],
        timeout: float,
        ignore: Sequence[str] = (),
        binary: str | None = None,
    ) -> None:
        self._select = tuple(select)
        self._ignore = tuple(ignore)
        self._timeout = timeout
        self._binary = binary if binary is not None else find_ruff_binary()

    @property
    def available(self) -> bool:
        """Whether a Ruff executable was found."""
        return self._binary is not None

    def build_command(self, filename: str) -> list[str]:
        """Assemble the Ruff argument vector."""
        if self._binary is None:
            raise RuntimeError("Ruff binary not available")
        command = [
            self._binary,
            "check",
            "--isolated",
            "--no-cache",
            "--exit-zero",
            "--quiet",
            "--output-format=json",
            f"--select={','.join(self._select)}",
        ]
        if self._ignore:
            command.append(f"--ignore={','.join(self._ignore)}")
        command += [f"--stdin-filename={filename}", "-"]
        return command

    def analyze(self, source: str, filename: str) -> AnalyzerResult:
        """Run Ruff and return its findings; failures are reported, not raised."""
        result = AnalyzerResult(name=self.name)
        if not self.available:
            result.status = ToolStatus.UNAVAILABLE
            result.detail = "ruff executable not found"
            return result
        with timed(result), tempfile.TemporaryDirectory(prefix="tp-ruff-") as workdir:
            try:
                output = run_tool(
                    self.build_command(filename),
                    cwd=Path(workdir),
                    timeout=self._timeout,
                    stdin=source,
                )
                if output.returncode != 0:
                    result.status = ToolStatus.FAILED
                    result.detail = output.stderr.strip()[:500] or f"exit code {output.returncode}"
                    return result
                result.findings = parse_ruff_output(output.stdout)
            except ToolTimeoutError as exc:
                result.status, result.detail = ToolStatus.TIMEOUT, str(exc)
            except (OSError, ValueError) as exc:
                logger.warning("Ruff failed: %s", exc)
                result.status, result.detail = ToolStatus.FAILED, str(exc)[:500]
        return result
