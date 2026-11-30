"""TestPilot native AST rules.

Each rule is a pure function ``(tree, context) -> Iterator[Finding]`` that only
*inspects* the syntax tree — no code is imported, compiled to bytecode or run.
Rules are registered in :data:`RULES`; the :class:`AstRuleAnalyzer` runs them
all and isolates failures so one buggy rule cannot break the whole analysis.

Design notes
------------
* Rules favour precision over recall: a false positive costs reviewer trust,
  so ambiguous patterns (e.g. tuple-unpacking targets) are deliberately
  skipped. Ruff and Pylint provide additional, complementary coverage.
* Name-resolution rules (unused imports/variables) use a conservative,
  module-wide notion of "used": any load of the name anywhere counts.
"""

from __future__ import annotations

import ast
import builtins
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from app.core.logging import get_logger
from app.schemas.analysis import Finding, ToolStatus
from app.services.static_analysis.base import AnalyzerResult, native_finding, timed

ANALYZER_NAME = "testpilot-ast"
logger = get_logger(__name__)

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_TERMINATORS = (ast.Return, ast.Raise, ast.Continue, ast.Break)


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Information available to every rule."""

    filename: str
    source: str

    @property
    def is_package_init(self) -> bool:
        """``__init__.py`` files conventionally re-export imports."""
        return self.filename == "__init__.py"


Rule = Callable[[ast.Module, RuleContext], Iterable[Finding]]


def _finding_at(rule_id: str, message: str, node: ast.AST) -> Finding:
    """Create a native finding anchored on ``node``'s source span."""
    return native_finding(
        rule_id,
        message,
        line=getattr(node, "lineno", 1),
        column=getattr(node, "col_offset", 0),
        end_line=getattr(node, "end_lineno", None),
        end_column=getattr(node, "end_col_offset", None),
        source=ANALYZER_NAME,
    )


def _walk_scope(node: ast.AST) -> Iterator[ast.AST]:
    """Yield descendants of ``node`` without entering nested scopes."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _SCOPE_NODES):
            yield from _walk_scope(child)


def _call_name(call: ast.Call) -> str:
    """Return a dotted name for a call target, e.g. ``'subprocess.run'``."""
    parts: list[str] = []
    node: ast.expr = call.func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _loaded_names(tree: ast.AST) -> set[str]:
    """All names read (or deleted) anywhere in ``tree``, incl. string annotations."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load | ast.Del):
            names.add(node.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    names |= _names_in_string_annotations(tree)
    return names


def _annotation_nodes(tree: ast.AST) -> Iterator[ast.expr]:
    for node in ast.walk(tree):
        if isinstance(node, ast.arg | ast.AnnAssign) and node.annotation is not None:
            yield node.annotation
        elif isinstance(node, FunctionNode) and node.returns is not None:
            yield node.returns


def _names_in_string_annotations(tree: ast.AST) -> set[str]:
    """Names referenced inside quoted (forward-reference) annotations."""
    names: set[str] = set()
    for annotation in _annotation_nodes(tree):
        for node in ast.walk(annotation):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                try:
                    parsed = ast.parse(node.value, mode="eval")
                except SyntaxError:
                    continue
                names |= {n.id for n in ast.walk(parsed) if isinstance(n, ast.Name)}
    return names


# --------------------------------------------------------------------------- #
# Unused code
# --------------------------------------------------------------------------- #
_IMPORT_GUARD_EXCEPTIONS = frozenset({"ImportError", "ModuleNotFoundError"})


def _guarded_import_ids(tree: ast.Module) -> set[int]:
    """IDs of imports inside ``try: ... except ImportError:`` availability checks."""
    guarded: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        handler_names: set[str] = set()
        for handler in node.handlers:
            types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            handler_names |= {t.id for t in types if isinstance(t, ast.Name)}
        if handler_names & _IMPORT_GUARD_EXCEPTIONS:
            for stmt in node.body:
                guarded |= {
                    id(n) for n in ast.walk(stmt) if isinstance(n, ast.Import | ast.ImportFrom)
                }
    return guarded


def _dunder_all(tree: ast.Module) -> set[str]:
    exported: set[str] = set()
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            targets, value = [node.target], node.value
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(
            value, ast.List | ast.Tuple
        ):
            exported |= {
                e.value
                for e in value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            }
    return exported


def _import_bindings(node: ast.Import | ast.ImportFrom) -> Iterator[tuple[str, str]]:
    """Yield ``(imported_name, bound_name)`` pairs that could be unused.

    Skips ``__future__`` imports, star imports and the explicit re-export
    idiom ``from x import y as y``.
    """
    if isinstance(node, ast.ImportFrom) and node.module == "__future__":
        return
    for alias in node.names:
        if alias.name == "*" or alias.asname == alias.name.rsplit(".", 1)[-1]:
            continue
        if alias.asname:
            yield alias.name, alias.asname
        elif isinstance(node, ast.Import):
            yield alias.name, alias.name.split(".", 1)[0]  # ``import a.b`` binds ``a``
        else:
            yield alias.name, alias.name


def check_unused_imports(tree: ast.Module, ctx: RuleContext) -> Iterator[Finding]:
    """TP101: an imported name is never referenced."""
    if ctx.is_package_init:
        return
    used = _loaded_names(tree) | _dunder_all(tree)
    guarded = _guarded_import_ids(tree)
    imports = (
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Import | ast.ImportFrom) and id(n) not in guarded
    )
    for node in imports:
        for imported, bound in _import_bindings(node):
            if bound not in used:
                yield _finding_at("TP101", f"'{imported}' is imported but never used.", node)


def _function_level_names(func: FunctionNode, kind: type[ast.Global | ast.Nonlocal]) -> set[str]:
    return {name for node in _walk_scope(func) if isinstance(node, kind) for name in node.names}


def _local_assignments(func: FunctionNode) -> Iterator[tuple[str, ast.AST]]:
    """Simple ``name = ...`` bindings and ``except ... as name`` in this scope."""
    for node in _walk_scope(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target.id, target
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            if isinstance(node.target, ast.Name):
                yield node.target.id, node.target
        elif isinstance(node, ast.ExceptHandler) and node.name:
            yield node.name, node


def check_unused_variables(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP102: a local variable is assigned but never read."""
    for func in ast.walk(tree):
        if not isinstance(func, FunctionNode):
            continue
        # ``locals()`` / ``vars()`` make every local potentially used.
        calls = {_call_name(n) for n in ast.walk(func) if isinstance(n, ast.Call)}
        if calls & {"locals", "vars"}:
            continue
        excluded = _function_level_names(func, ast.Global) | _function_level_names(
            func, ast.Nonlocal
        )
        used = _loaded_names(func)
        reported: set[str] = set()
        for name, node in _local_assignments(func):
            if name in used or name in excluded or name in reported or name.startswith("_"):
                continue
            reported.add(name)
            yield _finding_at("TP102", f"Local variable '{name}' is assigned but never used.", node)


# --------------------------------------------------------------------------- #
# Logic errors
# --------------------------------------------------------------------------- #
_MUTABLE_FACTORIES = frozenset(
    {
        "list",
        "dict",
        "set",
        "bytearray",
        "defaultdict",
        "collections.defaultdict",
        "deque",
        "collections.deque",
        "OrderedDict",
        "collections.OrderedDict",
        "Counter",
        "collections.Counter",
    }
)
_MUTABLE_LITERALS = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)


def _is_mutable_default(node: ast.expr) -> bool:
    if isinstance(node, _MUTABLE_LITERALS):
        return True
    return isinstance(node, ast.Call) and _call_name(node) in _MUTABLE_FACTORIES


def check_mutable_defaults(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP201: mutable default argument shared across calls."""
    for func in ast.walk(tree):
        if not isinstance(func, FunctionNode | ast.Lambda):
            continue
        defaults = [*func.args.defaults, *(d for d in func.args.kw_defaults if d is not None)]
        for default in defaults:
            if _is_mutable_default(default):
                name = getattr(func, "name", "<lambda>")
                yield _finding_at(
                    "TP201",
                    f"Mutable default argument in '{name}' is shared between calls.",
                    default,
                )


def _catches_broadly(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    return isinstance(handler.type, ast.Name) and handler.type.id in {"Exception", "BaseException"}


def _is_noop_body(body: list[ast.stmt]) -> bool:
    return all(
        isinstance(s, ast.Pass)
        or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is ...)
        for s in body
    )


def check_exception_handling(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP202 bare ``except:``; TP203 broad exception silently swallowed."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if node.type is None:
            yield _finding_at("TP202", "Bare 'except:' catches every exception.", node)
        if _catches_broadly(node) and _is_noop_body(node.body):
            yield _finding_at("TP203", "Exception is caught and silently discarded.", node)


def _is_literal(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return node.value is not None and not isinstance(node.value, bool) and node.value is not ...
    return isinstance(node, ast.List | ast.Dict | ast.Set | ast.Tuple | ast.JoinedStr)


def _comparison_pairs(node: ast.Compare) -> Iterator[tuple[ast.expr, ast.cmpop, ast.expr]]:
    left = node.left
    for op, right in zip(node.ops, node.comparators, strict=True):
        yield left, op, right
        left = right


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_simple_reference(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return True
    return isinstance(node, ast.Attribute) and _is_simple_reference(node.value)


def check_comparisons(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP204 ``== None``; TP205 ``is`` with a literal; TP208 self-comparison."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        for left, op, right in _comparison_pairs(node):
            if isinstance(op, ast.Eq | ast.NotEq) and (_is_none(left) or _is_none(right)):
                yield _finding_at("TP204", "Comparison to None should use 'is' / 'is not'.", node)
            elif isinstance(op, ast.Is | ast.IsNot) and (_is_literal(left) or _is_literal(right)):
                yield _finding_at(
                    "TP205",
                    "'is' comparison with a literal checks identity, not equality.",
                    node,
                )
            elif _is_simple_reference(left) and ast.dump(left) == ast.dump(right):
                yield _finding_at("TP208", f"'{ast.unparse(left)}' is compared with itself.", node)


def check_assert_tuple(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP206: ``assert (cond, "msg")`` is always true."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Tuple) and node.test.elts:
            yield _finding_at("TP206", "Assertion on a non-empty tuple is always true.", node)


def _statement_blocks(tree: ast.AST) -> Iterator[list[ast.stmt]]:
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                yield block


def check_unreachable_code(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP207: statements following return/raise/break/continue in the same block."""
    for block in _statement_blocks(tree):
        for index, stmt in enumerate(block[:-1]):
            if isinstance(stmt, _TERMINATORS):
                keyword = type(stmt).__name__.lower()
                yield _finding_at(
                    "TP207", f"Code after '{keyword}' can never be executed.", block[index + 1]
                )
                break


def _constant_truthiness(node: ast.expr) -> bool | None:
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.Tuple | ast.List | ast.Set | ast.Dict):
        elements = node.keys if isinstance(node, ast.Dict) else node.elts
        return bool(elements)
    return None


def check_constant_conditions(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP209: ``if``/ternary on a constant, or ``while`` on a falsy constant."""
    for node in ast.walk(tree):
        if isinstance(node, ast.If | ast.IfExp):
            value = _constant_truthiness(node.test)
            if value is not None:
                yield _finding_at(
                    "TP209", f"Condition is always {value}; one branch is dead code.", node.test
                )
        elif isinstance(node, ast.While) and _constant_truthiness(node.test) is False:
            yield _finding_at(
                "TP209", "Loop condition is always False; body never runs.", node.test
            )


def _dict_key_identity(key: ast.expr) -> object | None:
    if isinstance(key, ast.Constant):
        return ("const", key.value)  # 1 and True intentionally collide, as at runtime
    if isinstance(key, ast.Name):
        return ("name", key.id)
    return None


def check_duplicate_dict_keys(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP210: the same literal key appears twice in a dict display."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        seen: set[object] = set()
        for key in node.keys:
            if key is None:  # ``**mapping`` unpacking
                continue
            identity = _dict_key_identity(key)
            if identity is None:
                continue
            if identity in seen:
                yield _finding_at("TP210", f"Dictionary key {ast.unparse(key)} is repeated.", key)
            seen.add(identity)


_BUILTIN_NAMES = frozenset(name for name in dir(builtins) if not name.startswith("_")) - {
    "copyright",
    "credits",
    "license",
    "exit",
    "quit",
    "help",
}


def _stored_names(targets: Iterable[ast.expr]) -> Iterator[ast.Name]:
    """Every ``Name`` bound by assignment targets (handles tuple unpacking)."""
    for target in targets:
        yield from (
            sub
            for sub in ast.walk(target)
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store)
        )


def _bindings_shadowing_builtins(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    # Class attributes (``id = Column(...)``) and methods do not shadow builtins.
    class_body_ids = {
        id(stmt) for node in ast.walk(tree) if isinstance(node, ast.ClassDef) for stmt in node.body
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            yield node.arg, node
        elif id(node) in class_body_ids:
            continue
        elif isinstance(node, FunctionNode | ast.ClassDef):
            yield node.name, node
        elif isinstance(node, ast.Assign):
            yield from ((n.id, n) for n in _stored_names(node.targets))
        elif isinstance(node, ast.AnnAssign | ast.For | ast.AsyncFor):
            yield from ((n.id, n) for n in _stored_names([node.target]))


def check_redefined_builtins(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP211: a binding shadows a Python builtin (``list = ...``, ``def f(id): ...``)."""
    reported: set[tuple[str, int]] = set()
    for name, node in _bindings_shadowing_builtins(tree):
        key = (name, getattr(node, "lineno", 0))
        if name in _BUILTIN_NAMES and key not in reported:
            reported.add(key)
            yield _finding_at("TP211", f"'{name}' shadows a Python builtin.", node)


def _finally_escapes(stmts: list[ast.stmt], loop_depth: int = 0) -> Iterator[ast.stmt]:
    for stmt in stmts:
        if isinstance(stmt, ast.Return) or (
            isinstance(stmt, ast.Break | ast.Continue) and loop_depth == 0
        ):
            yield stmt
            continue
        if isinstance(stmt, _SCOPE_NODES):
            continue
        nested_depth = loop_depth + isinstance(stmt, ast.For | ast.AsyncFor | ast.While)
        for field in ("body", "orelse", "finalbody"):
            yield from _finally_escapes(getattr(stmt, field, []) or [], nested_depth)
        for handler in getattr(stmt, "handlers", []) or []:
            yield from _finally_escapes(handler.body, nested_depth)


def check_finally_control_flow(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP212: ``return``/``break``/``continue`` inside ``finally`` swallows exceptions."""
    try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    for node in ast.walk(tree):
        if isinstance(node, try_types) and node.finalbody:
            for stmt in _finally_escapes(node.finalbody):
                keyword = type(stmt).__name__.lower()
                yield _finding_at(
                    "TP212", f"'{keyword}' inside 'finally' discards in-flight exceptions.", stmt
                )


def _is_overload_style(node: FunctionNode | ast.ClassDef) -> bool:
    """Decorators that legitimately allow re-definition (setters, overloads, register)."""
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute):  # @prop.setter, @func.register, @typing.overload
            return True
        if isinstance(target, ast.Name) and target.id == "overload":
            return True
    return False


def check_redefinitions(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP213: a function/class is defined twice in the same block."""
    for block in _statement_blocks(tree):
        seen: dict[str, int] = {}
        for stmt in block:
            if not isinstance(stmt, FunctionNode | ast.ClassDef) or _is_overload_style(stmt):
                continue
            if stmt.name in seen:
                yield _finding_at(
                    "TP213",
                    f"'{stmt.name}' redefines the definition on line {seen[stmt.name]}.",
                    stmt,
                )
            seen[stmt.name] = stmt.lineno


# --------------------------------------------------------------------------- #
# Security smells
# --------------------------------------------------------------------------- #
_SHELL_CALLS = frozenset(
    {"run", "call", "Popen", "check_call", "check_output", "getoutput", "getstatusoutput"}
)
_DESERIALIZERS = frozenset(
    {
        "pickle.load",
        "pickle.loads",
        "cPickle.load",
        "cPickle.loads",
        "marshal.load",
        "marshal.loads",
        "dill.load",
        "dill.loads",
        "shelve.open",
        "yaml.unsafe_load",
        "jsonpickle.decode",
    }
)
_SAFE_YAML_LOADERS = frozenset({"SafeLoader", "CSafeLoader", "BaseLoader"})


def _has_true_keyword(call: ast.Call, name: str) -> bool:
    return any(
        kw.arg == name and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in call.keywords
    )


def _is_unsafe_yaml_load(call: ast.Call, name: str) -> bool:
    if name != "yaml.load":
        return False
    loader: ast.expr | None = next((kw.value for kw in call.keywords if kw.arg == "Loader"), None)
    if loader is None and len(call.args) >= 2:
        loader = call.args[1]
    if loader is None:
        return True
    loader_name = loader.attr if isinstance(loader, ast.Attribute) else getattr(loader, "id", "")
    return loader_name not in _SAFE_YAML_LOADERS


def check_dangerous_calls(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP301-TP305: eval/exec, shell=True, os.system, unsafe deserialization."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        short = name.rsplit(".", 1)[-1]
        if name in {"eval", "builtins.eval"}:
            yield _finding_at("TP301", "Use of eval() can execute arbitrary code.", node)
        elif name in {"exec", "builtins.exec"}:
            yield _finding_at("TP302", "Use of exec() can execute arbitrary code.", node)
        elif short in _SHELL_CALLS and _has_true_keyword(node, "shell"):
            yield _finding_at(
                "TP303", f"{name}() with shell=True is vulnerable to shell injection.", node
            )
        elif name in {"os.system", "os.popen"}:
            yield _finding_at("TP304", f"{name}() runs a command through the shell.", node)
        elif name in _DESERIALIZERS or _is_unsafe_yaml_load(node, name):
            yield _finding_at(
                "TP305", f"{name}() can execute arbitrary code on untrusted input.", node
            )


_SECRET_NAME = re.compile(
    r"(pass(word|wd)?|pwd|secret|api_?key|access_?key|private_?key|auth_?token|token)$",
    re.IGNORECASE,
)


def _looks_like_secret(name: str, value: ast.expr | None) -> bool:
    if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
        return False
    return bool(value.value.strip()) and bool(_SECRET_NAME.search(name))


def _secret_candidates(tree: ast.Module) -> Iterator[tuple[str, ast.expr | None, ast.AST]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target.id, node.value, node
                elif isinstance(target, ast.Attribute):
                    yield target.attr, node.value, node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.target.id, node.value, node
        elif isinstance(node, ast.keyword) and node.arg:
            yield node.arg, node.value, node.value
        elif isinstance(node, ast.Compare) and isinstance(node.left, ast.Name):
            for comparator in node.comparators:
                yield node.left.id, comparator, node


def check_hardcoded_secrets(tree: ast.Module, _ctx: RuleContext) -> Iterator[Finding]:
    """TP306: a string literal assigned to (or compared with) a secret-like name."""
    for name, value, anchor in _secret_candidates(tree):
        if _looks_like_secret(name, value):
            yield _finding_at("TP306", f"Possible hard-coded secret assigned to '{name}'.", anchor)


RULES: tuple[Rule, ...] = (
    check_unused_imports,
    check_unused_variables,
    check_mutable_defaults,
    check_exception_handling,
    check_comparisons,
    check_assert_tuple,
    check_unreachable_code,
    check_constant_conditions,
    check_duplicate_dict_keys,
    check_redefined_builtins,
    check_finally_control_flow,
    check_redefinitions,
    check_dangerous_calls,
    check_hardcoded_secrets,
)


class AstRuleAnalyzer:
    """Runs every registered native rule over a parsed module."""

    name = ANALYZER_NAME

    def __init__(self, rules: Iterable[Rule] = RULES) -> None:
        self._rules = tuple(rules)

    def analyze(self, tree: ast.Module, ctx: RuleContext) -> AnalyzerResult:
        """Apply all rules; a crashing rule is logged and reported, not raised."""
        result = AnalyzerResult(name=self.name)
        failed: list[str] = []
        with timed(result):
            for rule in self._rules:
                try:
                    result.findings.extend(rule(tree, ctx))
                except Exception:  # isolate rule bugs from the overall analysis
                    logger.exception("Rule %s crashed on %s", rule.__name__, ctx.filename)
                    failed.append(rule.__name__)
        if failed:
            result.status = ToolStatus.FAILED if len(failed) == len(self._rules) else ToolStatus.OK
            result.detail = f"rules failed: {', '.join(failed)}"
        return result
