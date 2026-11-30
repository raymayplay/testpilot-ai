"""Tests for the ``testpilot-analyze`` CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, main

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def test_text_output(capsys) -> None:
    code = main([str(EXAMPLES / "buggy_inventory.py"), "--no-pylint"])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "Quality score" in out
    assert "TP205" in out


def test_json_output_is_valid(capsys) -> None:
    main([str(EXAMPLES / "clean_module.py"), "--json", "--no-pylint", "--no-ruff"])
    report = json.loads(capsys.readouterr().out)
    assert report["filename"] == "clean_module.py"


def test_fail_on_threshold(capsys) -> None:
    assert main([str(EXAMPLES / "buggy_inventory.py"), "--no-pylint", "--fail-on", "high"]) == (
        EXIT_FINDINGS
    )
    assert main([str(EXAMPLES / "clean_module.py"), "--no-pylint", "--fail-on", "low"]) == EXIT_OK
    capsys.readouterr()


def test_missing_file_is_usage_error(capsys, tmp_path: Path) -> None:
    assert main([str(tmp_path / "missing.py")]) == EXIT_ERROR
    assert "error:" in capsys.readouterr().err
