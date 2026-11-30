"""Shared pytest fixtures."""

from __future__ import annotations

import ast
import textwrap
from collections.abc import Callable

import pytest

from app.core.config import Settings
from app.schemas.analysis import Finding
from app.services.static_analysis.ast_rules import RULES, AstRuleAnalyzer, RuleContext


@pytest.fixture
def settings() -> Settings:
    """Settings with deterministic test defaults (no .env influence)."""
    return Settings(_env_file=None, environment="test")


@pytest.fixture
def run_rules() -> Callable[..., list[Finding]]:
    """Run native AST rules on dedented source and return findings."""

    def _run(source: str, filename: str = "sample.py") -> list[Finding]:
        code = textwrap.dedent(source)
        tree = ast.parse(code)
        result = AstRuleAnalyzer(RULES).analyze(tree, RuleContext(filename, code))
        return result.findings

    return _run


def rule_ids(findings: list[Finding]) -> list[str]:
    """Rule IDs in order, for concise assertions."""
    return [f.rule_id for f in findings]
