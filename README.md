# TestPilot AI

**AI-powered software testing and code quality analysis for Python.**

TestPilot AI analyses source code, flags likely defects with calibrated severity,
and — in upcoming milestones — uses a *local* LLM (Ollama + Qwen2.5-Coder) to
review code and generate pytest suites that run inside a locked-down Docker
sandbox, with coverage-driven feedback.

> **Status:** Milestone 1 of 10 complete — backend foundation and static analysis.
> See [docs/roadmap.md](docs/roadmap.md).

---

## What works today

| Capability | Details |
|---|---|
| Syntax validation | `ast.parse`, plus Ruff's error-tolerant parser to report several syntax errors at once |
| 26 native rules | 21 AST rules plus syntax and 4 complexity rules: Unused imports/variables, mutable defaults, `is` with literals, always-true asserts, unreachable code, `return` in `finally`, duplicate dict keys, shadowed builtins, redefinitions, `eval`/`exec`, `shell=True`, `os.system`, unsafe deserialisation, hard-coded secrets, … |
| Complexity metrics | McCabe cyclomatic complexity, nesting depth, argument count, statement count, LOC/comment/blank lines — per function |
| Ruff + Pylint | Run concurrently in hardened subprocesses; results normalised into one schema |
| Cross-tool corroboration | Equivalent findings are merged; `detected_by` lists every analyser that agreed |
| Severity & scoring | `critical/high/medium/low/info`, a transparent 0–100 quality score and an A–F grade |
| REST API | FastAPI with OpenAPI docs, JSON and file-upload endpoints, uniform error envelope |
| CLI | `testpilot-analyze file.py [--json] [--fail-on high]`, usable as a CI quality gate |

Example (trimmed) from `examples/buggy_inventory.py`:

```text
Quality score: 1.0/100 (grade F) · 24 findings · syntax valid
    22:7   HIGH     TP205   'is' comparison with a literal checks identity, not equality.  [testpilot-ast,ruff,pylint]
    42:4   HIGH     TP206   Assertion on a non-empty tuple is always true.                 [testpilot-ast,ruff,pylint]
    53:8   HIGH     TP212   'return' inside 'finally' discards in-flight exceptions.        [testpilot-ast,ruff,pylint]
    16:29  MEDIUM   TP201   Mutable default argument in 'add_item' is shared between calls. [testpilot-ast,ruff,pylint]
    56:0   MEDIUM   TP401   'classify' has cyclomatic complexity 16 (threshold 10).          [testpilot-complexity]
```

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -e ".[dev]"
```

Analyse a file from the command line:

```bash
testpilot-analyze examples/buggy_inventory.py
```

Run the API (interactive docs at <http://127.0.0.1:8000/docs>):

```bash
./scripts/run_api.sh
```

```bash
curl -s -F "file=@examples/buggy_inventory.py" http://127.0.0.1:8000/api/v1/analysis/static/upload
```

Run the full local quality gate (lint, format, tests, coverage ≥ 90 %):

```bash
./scripts/check.sh
```

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Liveness, version, external tool availability |
| `POST` | `/api/v1/analysis/static` | JSON body `{filename, source_code, options}` |
| `POST` | `/api/v1/analysis/static/upload` | Multipart `.py` upload; `?enable_ruff=` / `?enable_pylint=` |

Errors always use `{"error": {"code": "...", "message": "..."}}`
(`validation_error`, `invalid_source` → 422, `source_too_large` → 413, `internal_error` → 500).

## Security model

* **Uploaded code is never executed in Milestone 1.** All analysis is static.
* External tools run with an argv vector (no shell), a timeout, a scrubbed
  environment (no inherited tokens or credentials), and a private temp directory.
* Ruff reads source from stdin with `--isolated`, so it ignores all config files.
* Pylint gets an explicit empty rcfile (rcfiles can contain an executable
  `init-hook`) and runs in isolated mode (`-I`). The file is always written under
  a fixed module name so an upload named `json.py` cannot shadow a module that
  Pylint imports.
* Filenames are restricted to plain `*.py` names, so no path traversal is possible. Size limits are
  enforced in bytes, uploads are read with a bounded read, and NUL bytes are rejected.

Test execution (Milestone 5) will run only inside Docker with no network, CPU/memory/time limits,
a read-only root filesystem and no host mounts.

## Configuration

All settings are environment variables with the `TESTPILOT_` prefix; see
[`.env.example`](.env.example) and [`backend/app/core/config.py`](backend/app/core/config.py).

## Project layout

```
backend/app/
  api/            HTTP routes and dependency wiring (no business logic)
  core/           settings, logging, domain exceptions
  schemas/        Pydantic models — the public contract
  services/
    static_analysis/   syntax, AST rules, complexity, Ruff/Pylint adapters, engine
  cli.py          command-line entry point
tests/unit, tests/integration
examples/         deliberately buggy and clean sample modules
docs/             architecture, rule catalogue, roadmap
scripts/          local dev helpers
```

Further reading: [Architecture](docs/architecture.md) · [Static analysis & rule catalogue](docs/static-analysis.md) · [Roadmap](docs/roadmap.md)

## License

MIT
