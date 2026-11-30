# Roadmap

| # | Milestone | Status |
|---|---|---|
| 1 | Backend foundation & static analysis | ✅ Complete |
| 2 | Advanced code analysis | ✅ Core complete (control flow, 4 new rules, suppressions, benchmark) |
| 3 | AI-powered code review (Ollama) | ✅ Complete as an agentic review with verified claims |
| 4 | Automated test generation | ⏭ Next |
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
  (Now 372 tests after Milestones 2–3.)

## Milestone 2 — delivered

* `flow.py` control-flow reasoning; TP207 rewritten on top of it.
* New rules TP214 inconsistent return, TP215 unreachable `except`,
  TP216 modification during iteration, TP217 `raise NotImplemented`.
* Scope-aware unused-variable analysis; placeholder-aware secret detection.
* Inline suppressions across tools; span-overlap merging; native-authoritative rules.
* Labelled benchmark (`testpilot-benchmark`) with a CI regression gate.

Still open from the original M2 scope: data-flow rules (use-before-assignment,
`None` dereference after `dict.get`, unclosed resources), maintainability index /
Halstead metrics, and multi-file (zip) analysis.

## Milestone 3 — delivered (agentic)

* `LLMProvider` abstraction + Ollama adapter (structured JSON output, local-only by default).
* Review agent: 7 read-only tools, self-repair, loop detection, step/time/context budgets.
* Deterministic claim verifier: grounding, line re-anchoring, static corroboration,
  confidence calibration.
* `POST /review/agent`, `testpilot-analyze --agent`, LLM status in `/health`.
* Not yet done: evaluation against a live model (no Ollama in CI).

## Milestone 4 — next

Agentic test generation: the agent proposes pytest cases (edge, boundary and invalid-input
tests), which are AST-validated and then executed in the Milestone 5 sandbox. The results
feed back into the loop, turning *plausible* AI claims into reproduced (confirmed) defects.
