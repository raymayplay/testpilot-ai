# Static Analysis

## Rule catalogue

Generated from `backend/app/services/static_analysis/rules.py` (the single
source of truth). "Also detected by" lists external checks that are merged
into the native finding when they report the same issue on the same line.

| ID | Canonical key | Severity | Category | Also detected by |
|---|---|---|---|---|
| `TP001` | `syntax-error` | critical | syntax | Ruff parse errors, Pylint `syntax-error` |
| `TP101` | `unused-import` | low | unused-code | Ruff `F401`, Pylint `unused-import` |
| `TP102` | `unused-variable` | low | unused-code | Ruff `F841`, Pylint `unused-variable` |
| `TP201` | `mutable-default-argument` | medium | logic | Ruff `B006`, Pylint `dangerous-default-value` |
| `TP202` | `bare-except` | medium | logic | Ruff `E722`, Pylint `bare-except` |
| `TP203` | `swallowed-exception` | medium | logic | Ruff `S110` |
| `TP204` | `none-comparison` | low | logic | Ruff `E711`, Pylint `singleton-comparison` |
| `TP205` | `is-literal-comparison` | high | logic | Ruff `F632`, Pylint `literal-comparison` |
| `TP206` | `assert-on-tuple` | high | logic | Ruff `F631`, Pylint `assert-on-tuple` |
| `TP207` | `unreachable-code` | medium | logic | Pylint `unreachable` |
| `TP208` | `self-comparison` | medium | logic | Ruff `PLR0124`, Pylint `comparison-with-itself` |
| `TP209` | `constant-condition` | low | logic | Pylint `using-constant-test` |
| `TP210` | `duplicate-dict-key` | medium | logic | Ruff `F601`, Pylint `duplicate-key` |
| `TP211` | `redefined-builtin` | low | suspicious | Pylint `redefined-builtin` |
| `TP212` | `control-flow-in-finally` | high | logic | Ruff `B012`, Pylint `lost-exception`, Pylint `return-in-finally` |
| `TP213` | `function-redefined` | medium | logic | Ruff `F811`, Pylint `function-redefined` |
| `TP214` | `inconsistent-return` ¹ | medium | logic | Pylint `inconsistent-return-statements` |
| `TP215` | `unreachable-except-handler` | medium | logic | Pylint `bad-except-order` |
| `TP216` | `modified-during-iteration` | high | logic | Pylint `modified-iterating-list`, Pylint `modified-iterating-dict`, Pylint `modified-iterating-set` |
| `TP217` | `raise-not-implemented` | high | logic | Ruff `F901`, Pylint `notimplemented-raised` |
| `TP301` | `eval-used` | high | security | Ruff `S307`, Pylint `eval-used` |
| `TP302` | `exec-used` | high | security | Ruff `S102`, Pylint `exec-used` |
| `TP303` | `subprocess-shell` | high | security | Ruff `S602` |
| `TP304` | `os-system` | high | security | Ruff `S605` |
| `TP305` | `unsafe-deserialization` | high | security | Ruff `S301` |
| `TP306` | `hardcoded-secret` ¹ | high | security | Ruff `S105`, Ruff `S106` |
| `TP401` | `high-complexity` | medium | complexity | — |
| `TP402` | `too-many-arguments` | low | complexity | — |
| `TP403` | `deep-nesting` | low | complexity | — |
| `TP404` | `long-function` | low | complexity | — |

¹ Native-authoritative: external findings for this rule are kept only when TestPilot's stricter native rule confirms them (see below).

External findings without a native equivalent keep the tool's own code (for
example Ruff `B904` or Pylint `R1710`) and receive a severity from
prefix/type mapping. See `ruff_runner.classify` and `pylint_runner.classify`.

## Design choices and known limitations

Native rules favour **precision over recall**. A noisy analyser trains engineers
to ignore it, so ambiguous patterns are deliberately skipped:

* **Unused variables (TP102)** ignore tuple-unpacking targets, `_`-prefixed
  names, `global`/`nonlocal` names, and functions that call `locals()`/`vars()`.
  Augmented assignment (`n += 1`) counts as a use.
* **Unused imports (TP101)** use a module-wide notion of "used" (any load of the
  name anywhere). Names in `__all__`, string annotations, `try/except ImportError`
  availability checks, `__init__.py` files and `import x as x` re-exports are
  never flagged. The trade-off is that an import shadowed by a same-named local
  binding can be missed.
* **Redefinition (TP213)** only compares definitions within the same block, so
  platform-conditional definitions in `if/else` branches are not flagged. Property
  setters, `@overload` and `@func.register` are exempt.
* **Hard-coded secrets (TP306)** match variable, attribute and keyword names
  ending in password/secret/token/api_key/… and assigned a non-empty string
  literal. Template placeholders (`${VAR}`, `<your-token>`, `{{ x }}`, `xxxx`)
  and upper-case label constants whose value is their own name (`TOKEN = "token"`)
  are ignored. Entropy analysis is not performed.
* **Control flow (TP207, TP214)** uses `flow.py`, a conservative "can execution
  fall through?" analysis covering `if/else`, `try/except/else/finally`, `with`,
  `while True` without `break`, exhaustive `match`, `for ... else`, `assert False`
  and non-returning calls (`sys.exit`, `os._exit`, `pytest.fail`, ...). Unknown
  constructs are assumed to fall through, so the rules stay silent rather than guess.
  A user-defined function that always raises is not known to be non-returning.
* **Inconsistent return (TP214)** ignores generators, bare `return` and explicit
  `return None`.
* **Unreachable `except` (TP215)** only resolves *builtin* exception classes;
  user-defined hierarchies are unknown statically and never flagged.
* **Modified during iteration (TP216)** covers `append/remove/pop/insert/clear/add/
  discard/update/...`, `del x[k]` and `x += ...` on the iterated collection
  (including `d.keys()/values()/items()`). A mutation immediately followed by
  `break`/`return`/`raise` is safe and not flagged. Iterating a copy
  (`list(x)`, `x[:]`) is not flagged.

## Inline suppressions

| Comment | Suppresses |
|---|---|
| `# testpilot: ignore` | every finding on the line |
| `# testpilot: ignore[TP101, TP302]` | the listed native rules |
| `# noqa` / `# noqa: F401, E501` | everything / the listed Ruff codes |
| `# pylint: disable=unused-import` | the listed Pylint symbols (`all` = everything) |

Codes resolve through the canonical registry, so `# noqa: F401` also hides
TestPilot's `TP101` and Pylint's `W0611` for the same import. Syntax errors
cannot be suppressed. The number hidden is reported as
`summary.suppressed_findings`; send `options.respect_suppressions=false` to see
everything.

## Cross-tool merging

1. Same canonical rule on the same line: merged.
2. Same canonical rule from *different* tools with overlapping source spans:
   merged. Tools anchor differently; for example, Pylint reports a duplicate
   dict key on the `{` line and TestPilot on the key.
3. **Native-authoritative rules** (marked ¹): an external finding that the
   native rule did not confirm is discarded when the native analyser ran
   successfully, and counted in `summary.overridden_external_findings`.
   Examples: Ruff `S105` flags `TOKEN_URL = "https://..."`, and Pylint `R1710`
   flags functions that always return `None` because one path says `return None`.

## Complexity metrics

| Metric | Definition |
|---|---|
| Cyclomatic complexity | 1 + `if`/`elif`, ternaries, loops, `except` handlers, `match` cases, each extra `and`/`or` operand, comprehension `for`/`if` clauses. Nested functions are scored separately. |
| Nesting depth | Deepest nesting of `if/for/while/with/try/match`. An `elif` chain counts as one level. |
| Argument count | All parameters including `*args`/`**kwargs`, excluding `self`/`cls` on non-static methods. |
| Statement count | Statements in the function body, excluding nested scopes. |

Complexity is computed **only natively**. Ruff's `C901`/`PLR09xx` and
Pylint's `too-many-*` size checks are disabled because each tool counts
slightly differently, and mixing them would produce near-duplicate findings
with inconsistent thresholds.

Thresholds (env vars): `TESTPILOT_COMPLEXITY_MEDIUM_THRESHOLD` (10; above this is
medium), `TESTPILOT_COMPLEXITY_HIGH_THRESHOLD` (20; above this is high),
`TESTPILOT_MAX_FUNCTION_ARGS` (6), `TESTPILOT_MAX_NESTING_DEPTH` (4),
`TESTPILOT_MAX_FUNCTION_STATEMENTS` (50).

## Quality score

```
score = max(0, 100 − Σ penalty(severity))
penalty: critical 25 · high 10 · medium 4 · low 1 · info 0
grade:   A ≥ 90 · B ≥ 80 · C ≥ 70 · D ≥ 60 · F < 60
```

The score is intentionally simple and explainable. It is **not normalised by
file size**, so it measures the absolute number and severity of issues in a file
rather than defect density. Density-based metrics are planned alongside the
maintainability index in Milestone 2.
