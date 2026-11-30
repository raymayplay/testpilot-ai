"""Tests for native AST rules: each rule must fire on the defect and stay quiet
on closely related correct code (false positives erode trust)."""

from __future__ import annotations

import ast

import pytest

from app.schemas.analysis import Severity, ToolStatus
from app.services.static_analysis.ast_rules import AstRuleAnalyzer, RuleContext
from tests.conftest import rule_ids

# (rule_id, defective source, expected line)
POSITIVE_CASES = [
    ("TP101", "import os\n", 1),
    ("TP101", "from typing import List\n", 1),
    ("TP101", "import os.path\n", 1),
    ("TP102", "def f():\n    x = 1\n    return 2\n", 2),
    ("TP102", "def f():\n    try:\n        pass\n    except ValueError as err:\n        pass\n", 4),
    ("TP201", "def f(a=[]):\n    return a\n", 1),
    ("TP201", "def f(*, a={}):\n    return a\n", 1),
    ("TP201", "def f(a=dict()):\n    return a\n", 1),
    ("TP202", "try:\n    pass\nexcept:\n    raise\n", 3),
    ("TP203", "try:\n    pass\nexcept Exception:\n    pass\n", 3),
    ("TP204", "def f(x):\n    return x == None\n", 2),
    ("TP205", "def f(x):\n    return x is 'a'\n", 2),
    ("TP205", "def f(x):\n    return x is not 42\n", 2),
    ("TP206", "def f(x):\n    assert (x, 'msg')\n", 2),
    ("TP207", "def f():\n    return 1\n    print('dead')\n", 3),
    ("TP207", "for i in range(3):\n    break\n    print(i)\n", 3),
    ("TP208", "def f(x):\n    return x == x\n", 2),
    ("TP208", "def f(o):\n    return o.a != o.a\n", 2),
    ("TP209", "if 0:\n    print('never')\n", 1),
    ("TP209", "while False:\n    pass\n", 1),
    ("TP210", "d = {'a': 1, 'a': 2}\n", 1),
    ("TP211", "list = [1, 2]\n", 1),
    ("TP211", "def f(id):\n    return id\n", 1),
    ("TP212", "def f():\n    try:\n        pass\n    finally:\n        return 1\n", 5),
    ("TP212", "for i in range(3):\n    try:\n        pass\n    finally:\n        break\n", 5),
    ("TP213", "def f():\n    pass\n\ndef f():\n    pass\n", 4),
    ("TP301", "eval('1+1')\n", 1),
    ("TP302", "exec('x = 1')\n", 1),
    ("TP303", "import subprocess\nsubprocess.run('ls', shell=True)\n", 2),
    ("TP304", "import os\nos.system('ls')\n", 2),
    ("TP305", "import pickle\npickle.loads(b'')\n", 2),
    ("TP305", "import yaml\nyaml.load('a: 1')\n", 2),
    ("TP306", "password = 'hunter2'\n", 1),
    ("TP306", "connect(api_key='abc123')\n", 1),
]

# Correct code that superficially resembles a defect.
NEGATIVE_CASES = [
    ("TP101", "import os\nprint(os.sep)\n"),
    ("TP101", "import os.path\nos.path.join('a')\n"),
    ("TP101", "from __future__ import annotations\n"),
    ("TP101", "from typing import List\n__all__ = ['List']\n"),
    ("TP101", "from x import y as y\n"),
    ("TP101", "try:\n    import ujson\nexcept ImportError:\n    ujson = None\n"),
    (
        "TP101",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from m import T\n"
        "def f(a: 'T') -> None:\n    return None\n",
    ),
    ("TP102", "def f():\n    x = 1\n    return x\n"),
    ("TP102", "def f():\n    _ignored = 1\n"),
    ("TP102", "def f():\n    a, b = 1, 2\n    return a\n"),
    ("TP102", "def f():\n    x = 1\n    def g():\n        return x\n    return g\n"),
    ("TP102", "def f():\n    global G\n    G = 1\n"),
    ("TP102", "def f():\n    x = 1\n    return locals()\n"),
    ("TP102", "def f():\n    n = 0\n    n += 1\n"),
    ("TP201", "def f(a=None, b=(), c=0):\n    return a, b, c\n"),
    ("TP202", "try:\n    pass\nexcept ValueError:\n    raise\n"),
    ("TP203", "try:\n    pass\nexcept Exception:\n    log()\n"),
    ("TP203", "try:\n    pass\nexcept KeyError:\n    pass\n"),
    ("TP204", "def f(x):\n    return x is None\n"),
    ("TP205", "def f(x):\n    return x is None or x is True\n"),
    ("TP206", "def f(x):\n    assert x, 'msg'\n"),
    ("TP207", "def f(x):\n    if x:\n        return 1\n    return 2\n"),
    ("TP208", "def f(a, b):\n    return a == b\n"),
    ("TP208", "import random\nrandom.random() == random.random()\n"),
    ("TP209", "while True:\n    break\n"),
    ("TP209", "DEBUG = False\nif DEBUG:\n    pass\n"),
    ("TP210", "d = {'a': 1, 'b': 2, **other}\n"),
    ("TP211", "class Row:\n    id = 1\n"),
    ("TP211", "obj.list = []\n"),
    (
        "TP212",
        "def f():\n    try:\n        pass\n    finally:\n        for i in range(2):\n"
        "            break\n",
    ),
    (
        "TP212",
        "def f():\n    try:\n        pass\n    finally:\n        def g():\n            return 1\n",
    ),
    (
        "TP213",
        "class A:\n    @property\n    def x(self):\n        return 1\n"
        "    @x.setter\n    def x(self, v):\n        pass\n",
    ),
    (
        "TP213",
        "from typing import overload\n@overload\ndef f(a: int) -> int: ...\n"
        "@overload\ndef f(a: str) -> str: ...\ndef f(a): return a\n",
    ),
    (
        "TP213",
        "import sys\nif sys.platform == 'win32':\n    def f(): pass\nelse:\n    def f(): pass\n",
    ),
    ("TP301", "import ast\nast.literal_eval('1')\n"),
    ("TP303", "import subprocess\nsubprocess.run(['ls'], check=True)\n"),
    ("TP305", "import yaml\nyaml.load('a: 1', Loader=yaml.SafeLoader)\n"),
    ("TP305", "import json\njson.loads('{}')\n"),
    ("TP306", "password = ''\n"),
    ("TP306", "password = os.environ['PASSWORD']\n"),
    ("TP306", "password_hint = 'favourite colour'\n"),
]


@pytest.mark.parametrize(("rule_id", "source", "line"), POSITIVE_CASES)
def test_rule_detects_defect(run_rules, rule_id: str, source: str, line: int) -> None:
    findings = [f for f in run_rules(source) if f.rule_id == rule_id]
    assert findings, f"{rule_id} did not fire on:\n{source}"
    assert findings[0].line == line
    assert findings[0].source == "testpilot-ast"
    assert findings[0].suggestion


@pytest.mark.parametrize(("rule_id", "source"), NEGATIVE_CASES)
def test_rule_ignores_correct_code(run_rules, rule_id: str, source: str) -> None:
    assert rule_id not in rule_ids(run_rules(source)), f"false positive for {rule_id}"


def test_package_init_reexports_are_not_unused(run_rules) -> None:
    assert "TP101" not in rule_ids(run_rules("from .core import thing\n", filename="__init__.py"))


def test_unused_variable_reported_once_per_name(run_rules) -> None:
    findings = run_rules("def f():\n    x = 1\n    x = 2\n")
    assert rule_ids(findings).count("TP102") == 1


def test_unreachable_reports_first_dead_statement_only(run_rules) -> None:
    findings = run_rules("def f():\n    return 1\n    a = 2\n    b = 3\n")
    assert [f.line for f in findings if f.rule_id == "TP207"] == [3]


def test_bare_except_pass_reports_both_issues(run_rules) -> None:
    ids = rule_ids(run_rules("try:\n    pass\nexcept:\n    pass\n"))
    assert {"TP202", "TP203"} <= set(ids)


def test_security_findings_are_high_severity(run_rules) -> None:
    findings = run_rules("eval('x')\n")
    assert findings[0].severity is Severity.HIGH


def test_crashing_rule_is_isolated() -> None:
    def broken_rule(_tree, _ctx):
        raise RuntimeError("boom")
        yield  # pragma: no cover - makes this a generator

    def ok_rule(tree, _ctx):
        return []

    analyzer = AstRuleAnalyzer([broken_rule, ok_rule])
    result = analyzer.analyze(ast.parse("x = 1"), RuleContext("a.py", "x = 1"))
    assert result.status is ToolStatus.OK
    assert "broken_rule" in (result.detail or "")


def test_all_rules_crashing_marks_failed() -> None:
    def broken_rule(_tree, _ctx):
        raise RuntimeError("boom")

    result = AstRuleAnalyzer([broken_rule]).analyze(ast.parse("x = 1"), RuleContext("a.py", ""))
    assert result.status is ToolStatus.FAILED
