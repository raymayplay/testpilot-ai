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


def test_agent_flag_degrades_gracefully_without_model(capsys, monkeypatch) -> None:
    from app.core.config import get_settings  # noqa: PLC0415

    monkeypatch.setenv("TESTPILOT_LLM_PROVIDER", "disabled")
    get_settings.cache_clear()
    try:
        code = main(
            [str(EXAMPLES / "buggy_inventory.py"), "--agent", "--no-pylint", "--fail-on", "high"]
        )
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert code == EXIT_FINDINGS  # gate still uses the static findings
    assert "status llm_unavailable" in out
    assert "Quality score" in out


def test_agent_json_output(capsys, monkeypatch) -> None:
    from app.core.config import get_settings  # noqa: PLC0415

    monkeypatch.setenv("TESTPILOT_LLM_PROVIDER", "disabled")
    get_settings.cache_clear()
    try:
        main([str(EXAMPLES / "clean_module.py"), "--agent", "--json", "--no-pylint"])
    finally:
        get_settings.cache_clear()
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "llm_unavailable"
    assert report["static_report"]["filename"] == "clean_module.py"
