# Roadmap

| # | Milestone | Status |
|---|---|---|
| 1 | Backend foundation & static analysis | ✅ Complete |
| 2 | Advanced code analysis | ⏭ Next |
| 3 | AI-powered code review (Ollama) | Planned |
| 4 | Automated test generation | Planned |
| 5 | Secure Docker execution | Planned |
| 6 | Coverage analysis | Planned |
| 7 | Streamlit dashboard | Planned |
| 8 | Database & reporting | Planned |
| 9 | Integration testing & CI/CD | Partially done (lint/test CI exists) |
| 10 | Documentation & deployment | Planned |

## Milestone 1 — delivered

* FastAPI app factory, env-based settings (`TESTPILOT_*`), structured errors, logging
  that never logs source code.
* Pydantic contract: `Finding`, `StaticAnalysisReport`, `CodeMetrics`, `ToolRun`, `AnalysisSummary`.
* 26 native rules (syntax, unused code, logic, security, complexity).
* Ruff and Pylint adapters with subprocess hardening, plus cross-tool de-duplication and corroboration.
* JSON and upload endpoints, CLI with `--fail-on` CI gate.
* 175 tests (unit and integration), 97 % line+branch coverage, GitHub Actions on Python 3.11–3.13.

## Milestone 2 — planned scope

* Control-flow graph per function: whole-function unreachable code, missing-return paths,
  and inconsistent returns (currently reported only by Pylint `R1710`).
* Simple data-flow: use-before-assignment, possible `None` dereference after `dict.get`,
  resources opened without `with`.
* Maintainability index and Halstead metrics, plus finding density per KLOC.
* Inline suppression (`# testpilot: ignore[TP101]`) and per-request rule selection.
* Multi-file (zip) analysis with a module dependency graph.
