"""Tests for Ruff/Pylint adapters and subprocess hardening.

Parser tests use recorded payloads and need no binaries. Tests marked
``integration`` invoke the real tools and are skipped if they are missing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.schemas.analysis import Category, Severity, ToolStatus
from app.services.static_analysis import _subprocess
from app.services.static_analysis._subprocess import ToolTimeoutError, run_tool, scrubbed_env
from app.services.static_analysis.pylint_runner import (
    TARGET_MODULE,
    PylintAnalyzer,
    parse_pylint_output,
    pylint_available,
)
from app.services.static_analysis.ruff_runner import (
    RuffAnalyzer,
    classify,
    find_ruff_binary,
    parse_ruff_output,
)

RUFF_PAYLOAD = json.dumps(
    [
        {
            "code": "F401",
            "message": "`os` imported but unused",
            "location": {"row": 1, "column": 8},
            "end_location": {"row": 1, "column": 10},
            "fix": {"message": "Remove unused import: `os`"},
        },
        {
            "code": "B904",
            "message": "Within an except clause, raise exceptions with `raise ... from err`",
            "location": {"row": 5, "column": 9},
            "end_location": {"row": 5, "column": 20},
            "fix": None,
        },
        {
            "code": "invalid-syntax",
            "message": "Expected an expression",
            "location": {"row": 3, "column": 5},
            "end_location": None,
        },
    ]
)

PYLINT_PAYLOAD = json.dumps(
    {
        "messages": [
            {
                "type": "warning",
                "symbol": "unused-import",
                "message": "Unused import os",
                "messageId": "W0611",
                "line": 1,
                "column": 0,
                "endLine": 1,
                "endColumn": 9,
            },
            {
                "type": "error",
                "symbol": "no-member",
                "message": "Module has no member x",
                "messageId": "E1101",
                "line": 4,
                "column": 4,
                "endLine": None,
                "endColumn": None,
            },
            {
                "type": "refactor",
                "symbol": "too-many-return-statements",
                "message": "Too many return statements",
                "messageId": "R0911",
                "line": 7,
                "column": 0,
                "endLine": 7,
                "endColumn": 5,
            },
        ]
    }
)


# --------------------------------------------------------------------------- #
# Ruff
# --------------------------------------------------------------------------- #
def test_parse_ruff_output_maps_native_and_external_codes() -> None:
    unused, bugbear, syntax = parse_ruff_output(RUFF_PAYLOAD)
    assert unused.canonical_rule == "unused-import"
    assert unused.severity is Severity.LOW  # taken from the native spec
    assert unused.column == 7  # converted from 1-based
    assert unused.suggestion == "Remove unused import: `os`"
    assert bugbear.canonical_rule == "ruff:B904"
    assert bugbear.severity is Severity.MEDIUM
    assert syntax.canonical_rule == "syntax-error"
    assert syntax.severity is Severity.CRITICAL
    assert syntax.message.startswith("SyntaxError:")


def test_parse_ruff_output_rejects_invalid_json() -> None:
    with pytest.raises(ValueError, match="invalid JSON"):
        parse_ruff_output("not json")


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("F821", (Severity.HIGH, Category.LOGIC)),
        ("F541", (Severity.MEDIUM, Category.LOGIC)),
        ("S608", (Severity.MEDIUM, Category.SECURITY)),
        ("PLE0101", (Severity.HIGH, Category.LOGIC)),
        ("ZZZ1", (Severity.LOW, Category.STYLE)),
    ],
)
def test_ruff_classification(code: str, expected: tuple[Severity, Category]) -> None:
    assert classify(code) == expected


def test_ruff_command_is_isolated() -> None:
    command = RuffAnalyzer(["F"], timeout=5, ignore=["S101"], binary="ruff").build_command("a.py")
    assert "--isolated" in command
    assert "--no-cache" in command
    assert "--ignore=S101" in command
    assert command[-1] == "-"  # source via stdin, never a path


def test_ruff_unavailable_is_reported_not_raised(monkeypatch) -> None:
    analyzer = RuffAnalyzer(["F"], timeout=5, binary="ruff")
    monkeypatch.setattr(analyzer, "_binary", None)
    result = analyzer.analyze("x = 1\n", "a.py")
    assert result.status is ToolStatus.UNAVAILABLE


def test_ruff_timeout_is_reported(monkeypatch) -> None:
    def _timeout(*_args, **_kwargs):
        raise ToolTimeoutError("ruff timed out")

    monkeypatch.setattr("app.services.static_analysis.ruff_runner.run_tool", _timeout)
    result = RuffAnalyzer(["F"], timeout=1, binary="ruff").analyze("x = 1\n", "a.py")
    assert result.status is ToolStatus.TIMEOUT


@pytest.mark.integration
@pytest.mark.skipif(find_ruff_binary() is None, reason="ruff not installed")
def test_ruff_real_run() -> None:
    result = RuffAnalyzer(["F"], timeout=30).analyze("import os\n", "a.py")
    assert result.status is ToolStatus.OK
    assert [f.rule_id for f in result.findings] == ["F401"]


# --------------------------------------------------------------------------- #
# Pylint
# --------------------------------------------------------------------------- #
def test_parse_pylint_output() -> None:
    unused, no_member, too_many = parse_pylint_output(PYLINT_PAYLOAD)
    assert unused.canonical_rule == "unused-import"
    assert unused.severity is Severity.LOW
    assert no_member.severity is Severity.HIGH
    assert no_member.canonical_rule == "pylint:no-member"
    assert too_many.category is Category.COMPLEXITY
    assert "(no-member)" in no_member.message


def test_pylint_command_uses_explicit_rcfile_and_isolated_python(tmp_path: Path) -> None:
    analyzer = PylintAnalyzer(disable=["C0114"], timeout=5)
    command = analyzer.build_command(tmp_path / "t.py", tmp_path / "rc")
    assert command[1] == "-I"
    assert f"--rcfile={tmp_path / 'rc'}" in command
    assert "--unsafe-load-any-extension=n" in command


def test_pylint_never_writes_user_filename(monkeypatch) -> None:
    """A file named like a stdlib module must not be importable by Pylint."""
    seen: dict[str, list[str]] = {}

    def _capture(argv, **kwargs):
        seen["argv"] = argv
        target = Path(argv[-1])
        assert target.name == f"{TARGET_MODULE}.py"
        assert sorted(p.name for p in target.parent.iterdir()) == [target.name]
        return _subprocess.ProcessOutput(0, '{"messages": []}', "")

    monkeypatch.setattr("app.services.static_analysis.pylint_runner.run_tool", _capture)
    result = PylintAnalyzer(disable=[], timeout=5).analyze("x = 1\n", "json.py")
    assert result.status is ToolStatus.OK
    assert "json.py" not in " ".join(seen["argv"])


def test_pylint_usage_error_is_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.static_analysis.pylint_runner.run_tool",
        lambda *_a, **_k: _subprocess.ProcessOutput(32, "", "bad option"),
    )
    result = PylintAnalyzer(disable=[], timeout=5).analyze("x = 1\n", "a.py")
    assert result.status is ToolStatus.FAILED
    assert result.detail == "bad option"


@pytest.mark.integration
@pytest.mark.skipif(not pylint_available(), reason="pylint not installed")
def test_pylint_real_run() -> None:
    result = PylintAnalyzer(disable=["C"], timeout=60).analyze("import os\n", "a.py")
    assert result.status is ToolStatus.OK
    assert "unused-import" in {f.canonical_rule for f in result.findings}


# --------------------------------------------------------------------------- #
# Subprocess hardening
# --------------------------------------------------------------------------- #
def test_scrubbed_env_drops_credentials(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    monkeypatch.setenv("GITHUB_TOKEN", "leak")
    monkeypatch.setenv("PYTHONPATH", "/evil")
    monkeypatch.setenv("PYLINTRC", "/evil/rc")
    env = scrubbed_env(tmp_path)
    assert "leak" not in env.values()
    assert "PYTHONPATH" not in env
    assert "PYLINTRC" not in env
    assert env["HOME"] == str(tmp_path)


def test_run_tool_enforces_timeout(tmp_path: Path) -> None:
    with pytest.raises(ToolTimeoutError):
        run_tool([sys.executable, "-c", "import time; time.sleep(5)"], cwd=tmp_path, timeout=0.5)


def test_run_tool_child_cannot_see_secrets(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TESTPILOT_FAKE_SECRET", "s3cr3t")
    out = run_tool(
        [sys.executable, "-c", "import os; print(os.environ.get('TESTPILOT_FAKE_SECRET'))"],
        cwd=tmp_path,
        timeout=10,
    )
    assert out.stdout.strip() == "None"
