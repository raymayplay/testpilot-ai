# Architecture

## Layering

```
┌──────────────────────────────┐   ┌────────────────────┐
│ frontend/ (Streamlit, M7)    │   │ cli.py             │
└──────────────┬───────────────┘   └─────────┬──────────┘
               │ HTTP / JSON                 │ direct call
┌──────────────▼─────────────────────────────▼──────────┐
│ api/        routes · dependency providers · errors   │  ← HTTP only
├────────────────────────────────────────────────────────┤
│ schemas/    Pydantic request/response models          │  ← the contract
├────────────────────────────────────────────────────────┤
│ services/   static_analysis (M1-2) · ai (M3-4)        │  ← business logic,
│             sandbox (M5) · coverage (M6) · reports (M8)│    no HTTP imports
├────────────────────────────────────────────────────────┤
│ repositories/ + models/ (SQLite, M8)                  │  ← persistence
├────────────────────────────────────────────────────────┤
│ core/       config · logging · exceptions             │  ← cross-cutting
└────────────────────────────────────────────────────────┘
```

Rules that keep the layers honest:

* **Services never import FastAPI.** They raise domain exceptions
  (`app.core.exceptions`), which `app.main` maps to HTTP status codes in one
  place. The CLI reuses the same services, which shows the separation works.
* **Schemas are the only shared vocabulary.** Every analyser, from native rules
  to Ruff and Pylint (and later the LLM), produces the same `Finding` model.
* **Dependencies are injected.** Routes obtain services through `api/deps.py`;
  tests replace them with `app.dependency_overrides`. `StaticAnalysisService`
  accepts each analyser as a constructor argument for the same reason.

Packages listed for later milestones (`repositories/`, `models/`, `frontend/`)
are created when they are implemented, not as empty placeholders.

## Static analysis pipeline (Milestone 1)

```
request ─► size check ─► parse ─┬─► native AST rules ───┐
                                ├─► complexity metrics ─┤
                                ├─► Ruff   (thread) ────┼─► merge/dedupe ─► score ─► report
                                └─► Pylint (thread) ────┘
```

| Module | Responsibility |
|---|---|
| `syntax.py` | Parse once; convert `SyntaxError`/`RecursionError` into `TP001` |
| `ast_rules.py` | 18 pure rule functions implementing TP101–TP306; a crashing rule is isolated and reported |
| `complexity.py` | Per-function metrics and threshold rules TP401–TP404 |
| `ruff_runner.py`, `pylint_runner.py` | Build the command, run it, parse JSON, map to canonical rules |
| `_subprocess.py` | The only place a process is spawned: argv-only, timeout, scrubbed env |
| `rules.py` | Canonical rule registry: severity, category, suggestion, external-code mapping |
| `flow.py` | Conservative control-flow reasoning ("can execution fall through?") |
| `suppressions.py` | `# noqa` / `# pylint: disable` / `# testpilot: ignore` across tools |
| `engine.py` | Orchestration, concurrency, span-aware de-duplication, native-authoritative filtering, scoring |

### Why canonical rules?

Ruff calls an unused import `F401` and Pylint calls it `W0611` / `unused-import`.
Mapping both to `unused-import` lets the engine merge them into one finding with
`detected_by: ["testpilot-ast", "ruff", "pylint"]`. That gives two things:

1. Reports without duplicates, using consistent native severity and wording.
2. A **corroboration signal**. A defect flagged independently by three analysers
   is more trustworthy than one flagged by a single heuristic. Milestone 3 uses
   the same signal when deciding whether an LLM-reported bug is *verified*,
   *corroborated*, or *unverified* (AI claims are never treated as confirmed
   on their own).

### Failure isolation

A missing or failing external tool never fails the request. Each analyser
reports a `ToolRun` (`ok`, `skipped`, `unavailable`, `timeout`, `failed`), and
the report always shows which analysers actually contributed.

## Planned components

| Milestone | Component | Notes |
|---|---|---|
| 3 ✅ | `services/llm/`, `services/agent/` | Delivered; see [agent.md](agent.md) |
| 4 | `services/testgen/` | Prompting for edge/boundary/invalid-input tests; generated tests are AST-validated |
| 5 | `services/sandbox/` | Docker: `--network none`, CPU/memory/pids limits, read-only rootfs, non-root, tmpfs workdir |
| 6 | `services/coverage/` | Coverage.py inside the sandbox; function- and branch-level gaps |
| 8 | `repositories/`, `models/` | SQLite persistence; JSON and HTML report rendering |
