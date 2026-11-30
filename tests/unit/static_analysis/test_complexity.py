"""Tests for complexity metrics and complexity findings."""

from __future__ import annotations

import ast
import textwrap

import pytest

from app.schemas.analysis import Severity
from app.services.static_analysis.complexity import (
    ComplexityAnalyzer,
    ComplexityThresholds,
    cyclomatic_complexity,
    function_metrics,
    line_metrics,
    max_nesting_depth,
)


def _func(source: str) -> ast.FunctionDef:
    node = ast.parse(textwrap.dedent(source)).body[0]
    assert isinstance(node, ast.FunctionDef)
    return node


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    return 1\n", 1),
        ("def f(x):\n    if x:\n        return 1\n    return 2\n", 2),
        (
            "def f(x):\n    if x:\n        pass\n    elif x > 1:\n        pass\n    else:\n"
            "        pass\n",
            3,
        ),
        ("def f(a, b, c):\n    return a and b or c\n", 3),
        ("def f(xs):\n    for x in xs:\n        while x:\n            x -= 1\n", 3),
        (
            "def f():\n    try:\n        pass\n    except ValueError:\n        pass\n"
            "    except KeyError:\n        pass\n",
            3,
        ),
        ("def f(xs):\n    return [x for x in xs if x if x > 1]\n", 4),
        ("def f(x):\n    return 1 if x else 2\n", 2),
        (
            "def f(x):\n    match x:\n        case 1:\n            pass\n        case _:\n"
            "            pass\n",
            3,
        ),
    ],
)
def test_cyclomatic_complexity(source: str, expected: int) -> None:
    assert cyclomatic_complexity(_func(source)) == expected


def test_nested_function_does_not_inflate_parent() -> None:
    func = _func("def f():\n    def g(x):\n        if x:\n            pass\n    return g\n")
    assert cyclomatic_complexity(func) == 1


def test_nesting_depth_ignores_elif_chain() -> None:
    func = _func(
        "def f(x):\n    if x == 1:\n        pass\n    elif x == 2:\n        pass\n"
        "    elif x == 3:\n        pass\n"
    )
    assert max_nesting_depth(func) == 1


def test_nesting_depth_counts_real_nesting() -> None:
    func = _func(
        "def f(xs):\n    for x in xs:\n        if x:\n            with open(x) as fh:\n"
        "                try:\n                    pass\n                except OSError:\n"
        "                    pass\n"
    )
    assert max_nesting_depth(func) == 4


def test_function_metrics_qualified_names_and_self_excluded() -> None:
    tree = ast.parse(
        "class A:\n    def m(self, a, b):\n        def inner():\n            pass\n"
        "    @staticmethod\n    def s(a, b):\n        pass\n\ndef top(*args, **kw):\n    pass\n"
    )
    metrics = {m.name: m for m in function_metrics(tree)}
    assert set(metrics) == {"A.m", "A.m.<locals>.inner", "A.s", "top"}
    assert metrics["A.m"].argument_count == 2
    assert metrics["A.s"].argument_count == 2
    assert metrics["top"].argument_count == 2


def test_line_metrics_counts_comments_blank_and_docstrings() -> None:
    source = '# header\n\ndef f():\n    """Doc\n\n    more."""\n    return "#not a comment"  # c\n'
    total, code, comments, blank = line_metrics(source)
    assert (total, code, comments, blank) == (7, 5, 1, 1)


def test_line_metrics_falls_back_on_untokenisable_source() -> None:
    total, _code, _comments, blank = line_metrics('x = """unterminated\n\n')
    assert total == 2
    assert blank == 1


def test_thresholds_produce_findings_with_escalation() -> None:
    branches = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(25))
    source = f"def big(x, a, b, c, d, e, f, g):\n{branches}    return -1\n"
    analyzer = ComplexityAnalyzer(ComplexityThresholds(max_statements=10))
    metrics, result = analyzer.analyze(ast.parse(source), source)
    by_rule = {f.rule_id: f for f in result.findings}
    assert by_rule["TP401"].severity is Severity.HIGH  # 26 > high threshold 20
    assert "TP402" in by_rule
    assert "TP404" in by_rule
    assert metrics.max_complexity == 26
    assert metrics.function_count == 1


def test_metrics_without_tree_still_count_lines() -> None:
    metrics, result = ComplexityAnalyzer().analyze(None, "def f(:\n")
    assert metrics.total_lines == 1
    assert metrics.functions == []
    assert result.findings == []
