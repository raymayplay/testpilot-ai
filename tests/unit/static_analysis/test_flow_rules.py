"""Tests for control-flow analysis and the rules built on it (TP207, TP214-TP217)."""

from __future__ import annotations

import ast
import textwrap

import pytest

from app.services.static_analysis.flow import can_fall_off_end, has_break, interrupts
from tests.conftest import rule_ids


def _stmt(source: str) -> ast.stmt:
    return ast.parse(textwrap.dedent(source)).body[0]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("return 1", True),
        ("raise ValueError", True),
        ("import sys\nsys.exit(1)", False),  # first statement is the import
        ("sys.exit(1)", True),
        ("os._exit(1)", True),
        ("assert False", True),
        ("assert x", False),
        ("print(1)", False),
        ("if x:\n    return 1\nelse:\n    return 2", True),
        ("if x:\n    return 1", False),
        ("if x:\n    return 1\nelif y:\n    raise E\nelse:\n    return 3", True),
        ("if x:\n    return 1\nelif y:\n    raise E", False),
        ("while True:\n    pass", True),
        ("while True:\n    if x:\n        break", False),
        ("while True:\n    for i in y:\n        break", True),  # inner break only
        ("while x:\n    return 1", False),
        ("for i in x:\n    return i", False),
        ("for i in x:\n    pass\nelse:\n    return 0", True),
        ("for i in x:\n    break\nelse:\n    return 0", False),
        ("with f:\n    return 1", True),
        ("try:\n    return 1\nexcept E:\n    return 2", True),
        ("try:\n    return 1\nexcept E:\n    pass", False),
        ("try:\n    x()\nexcept E:\n    return 2\nelse:\n    return 1", True),
        ("try:\n    x()\nfinally:\n    return 1", True),
        ("match x:\n    case 1:\n        return 1\n    case _:\n        return 0", True),
        ("match x:\n    case 1:\n        return 1\n    case 2:\n        return 0", False),
        ("match x:\n    case 1:\n        return 1\n    case y if y:\n        return 0", False),
    ],
)
def test_interrupts(source: str, expected: bool) -> None:
    assert interrupts(_stmt(source)) is expected


def test_has_break_ignores_nested_loops_and_functions() -> None:
    loop = _stmt("while True:\n    for i in x:\n        break\n    def f():\n        pass\n")
    assert isinstance(loop, ast.While)
    assert has_break(loop) is False


def test_can_fall_off_end() -> None:
    func = _stmt("def f(x):\n    if x:\n        return 1\n")
    assert isinstance(func, ast.FunctionDef)
    assert can_fall_off_end(func)


POSITIVE = [
    (
        "TP207",
        "def f(x):\n    if x:\n        return 1\n    else:\n        return 2\n    y = 3\n",
        6,
    ),
    ("TP207", "import sys\ndef f():\n    sys.exit(1)\n    g()\n", 4),
    ("TP207", "def f(q):\n    while True:\n        q.get()\n    q.close()\n", 4),
    ("TP207", "def f(x):\n    match x:\n        case _:\n            return 1\n    return 2\n", 5),
    ("TP214", "def f(x):\n    if x:\n        return 1\n", 1),
    ("TP214", "def f(xs):\n    for x in xs:\n        return x\n", 1),
    ("TP214", "async def f(x):\n    if x:\n        return 1\n", 1),
    ("TP215", "try:\n    pass\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n", 5),
    (
        "TP215",
        "try:\n    pass\nexcept OSError:\n    pass\nexcept (FileNotFoundError, "
        "PermissionError):\n    pass\n",
        5,
    ),
    ("TP216", "def f(xs):\n    for x in xs:\n        xs.append(x)\n", 3),
    ("TP216", "def f(d):\n    for k in d.keys():\n        d.pop(k)\n", 3),
    ("TP216", "def f(d):\n    for k, v in d.items():\n        del d[k]\n", 3),
    ("TP216", "def f(s):\n    for x in s:\n        s += [x]\n", 3),
    (
        "TP216",
        "def f(xs, ys):\n    for x in xs:\n        for y in ys:\n            xs.remove(x)\n"
        "            break\n",
        4,
    ),
    ("TP217", "def f():\n    raise NotImplemented\n", 2),
    ("TP217", "def f():\n    raise NotImplemented('x')\n", 2),
]

NEGATIVE = [
    ("TP207", "def f(x):\n    if x:\n        return 1\n    y = 3\n    return y\n"),
    (
        "TP207",
        "def f(q):\n    while True:\n        if q.empty():\n            break\n    q.close()\n",
    ),
    ("TP207", "def f(x):\n    try:\n        x()\n    except E:\n        return 1\n    return 2\n"),
    ("TP214", "def f(x):\n    if x:\n        return 1\n    return 0\n"),
    ("TP214", "def f(x):\n    if x:\n        return\n    print(x)\n"),
    ("TP214", "def f(x):\n    if x:\n        return None\n"),
    ("TP214", "def f(x):\n    if x:\n        yield 1\n        return 2\n"),
    ("TP214", "def f(x):\n    if x:\n        return 1\n    raise ValueError\n"),
    ("TP214", "import sys\ndef f(x):\n    if x:\n        return 1\n    sys.exit(1)\n"),
    ("TP214", "def f(q):\n    while True:\n        if q:\n            return q\n"),
    ("TP214", "def f(x):\n    def g():\n        return 1\n    print(g)\n"),
    ("TP215", "try:\n    pass\nexcept ValueError:\n    pass\nexcept Exception:\n    pass\n"),
    ("TP215", "try:\n    pass\nexcept MyError:\n    pass\nexcept ValueError:\n    pass\n"),
    (
        "TP215",
        "try:\n    pass\nexcept OSError:\n    pass\nexcept (FileNotFoundError, MyError):\n"
        "    pass\n",
    ),
    ("TP216", "def f(xs):\n    for x in list(xs):\n        xs.remove(x)\n"),
    ("TP216", "def f(xs):\n    for x in xs[:]:\n        xs.remove(x)\n"),
    (
        "TP216",
        "def f(xs, t):\n    for x in xs:\n        if x == t:\n            xs.remove(x)\n"
        "            break\n",
    ),
    ("TP216", "def f(xs, t):\n    for x in xs:\n        xs.remove(x)\n        return x\n"),
    ("TP216", "def f(xs):\n    for i, x in enumerate(xs):\n        xs[i] = x * 2\n"),
    ("TP216", "def f(xs, out):\n    for x in xs:\n        out.append(x)\n"),
    ("TP216", "def f(xs):\n    for x in xs:\n        def g():\n            xs.append(1)\n"),
    ("TP217", "def f():\n    raise NotImplementedError\n"),
    ("TP217", "def f(o):\n    return NotImplemented\n"),
]


@pytest.mark.parametrize(("rule_id", "source", "line"), POSITIVE)
def test_flow_rule_detects_defect(run_rules, rule_id: str, source: str, line: int) -> None:
    hits = [f.line for f in run_rules(source) if f.rule_id == rule_id]
    assert line in hits, f"{rule_id} expected on line {line}, got {hits}:\n{source}"


@pytest.mark.parametrize(("rule_id", "source"), NEGATIVE)
def test_flow_rule_ignores_correct_code(run_rules, rule_id: str, source: str) -> None:
    assert rule_id not in rule_ids(run_rules(source)), f"false positive for {rule_id}"


def test_unreachable_message_explains_cause(run_rules) -> None:
    [finding] = [
        f for f in run_rules("import sys\nsys.exit(0)\nprint(1)\n") if f.rule_id == "TP207"
    ]
    assert "sys.exit()" in finding.message


@pytest.mark.parametrize(
    ("source", "flagged"),
    [
        (
            "def f():\n    result = 1\n    def g():\n        result = 2\n        return result\n"
            "    return g\n",
            True,
        ),
        ("def f():\n    result = 1\n    def g():\n        return result\n    return g\n", False),
        (
            "def f():\n    n = 0\n    def g():\n        nonlocal n\n        n += 1\n    return g\n",
            False,
        ),
        (
            "def f():\n    n = 0\n    class C:\n        def m(self):\n            return n\n"
            "    return C\n",
            False,
        ),
        ("def f():\n    n = 0\n    return lambda: n\n", False),
        ("def f():\n    n = 0\n    return lambda n: n\n", True),
        ("def f():\n    n = 0\n    return [n for _ in range(3)]\n", False),
    ],
)
def test_unused_variable_is_scope_aware(run_rules, source: str, flagged: bool) -> None:
    assert ("TP102" in rule_ids(run_rules(source))) is flagged


@pytest.mark.parametrize(
    "source",
    [
        'API_TOKEN = "${API_TOKEN}"\n',
        'API_TOKEN = "$API_TOKEN"\n',
        'API_TOKEN = "<your-token>"\n',
        'API_TOKEN = "{{ token }}"\n',
        'password = "your_password_here"\n',
        'password = "xxxxxxxx"\n',
        'TOKEN = "token"\n',
        'AUTH_TOKEN = "token"\n',
    ],
)
def test_secret_placeholders_are_not_flagged(run_rules, source: str) -> None:
    assert "TP306" not in rule_ids(run_rules(source))


@pytest.mark.parametrize(
    "source",
    ['password = "password"\n', 'API_TOKEN = "ghp_abc123def"\n', 'auth_token = "token-9f8e"\n'],
)
def test_real_secrets_still_flagged(run_rules, source: str) -> None:
    assert "TP306" in rule_ids(run_rules(source))
