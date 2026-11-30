# Agentic AI Review

`POST /api/v1/review/agent` (or `testpilot-analyze file.py --agent`) runs the
full static analysis, then a **tool-using review agent** on a *local* model
(Ollama, default `qwen2.5-coder:7b`). Every claim the agent makes is then
**deterministically verified** against the source.

```
static analysis ─► ReviewContext (source + AST + findings)
                         │
   ┌──── ReviewAgent loop (≤ max_steps, ≤ timeout) ────────────────────────┐
   │  LLM ──JSON action──► Pydantic validation ──invalid──► repair prompt   │
   │   ▲                        │ call_tool                                 │
   │   └── observation ◄── read-only tools                                  │
   │       (truncated,         get_static_findings · list_functions         │
   │        compacted)         get_function · read_lines · search_code      │
   │                           find_usages · check_claim                    │
   └─────────────────────────── finish → claims ────────────────────────────┘
                         │
   ClaimVerifier: line exists? evidence verbatim in file? → re-anchor wrong
   line numbers → corroborate with static findings → calibrate confidence
                         │
   corroborated · plausible · rejected   (never "confirmed")
```

## Running it locally

```bash
ollama pull qwen2.5-coder:7b
```

```bash
ollama serve
```

```bash
testpilot-analyze examples/buggy_inventory.py --agent
```

If Ollama is not running, or the model has not been pulled, the command and the
API still return the full static report, with `status: llm_unavailable` and a
reason (e.g. `run: ollama pull qwen2.5-coder:7b`). `GET /api/v1/health` reports
model readiness under `llm`.

Any Ollama model can be used via `TESTPILOT_LLM_MODEL`. Another runtime needs one
class implementing `LLMProvider` (`complete()` and `availability()`) in
`backend/app/services/llm/`.

## The loop

| Concern | Mechanism |
|---|---|
| Structured output | Ollama `format` = `AgentAction` JSON schema; temperature 0 |
| Invalid output | Strict Pydantic validation; errors fed back for **self-repair** (`TESTPILOT_AGENT_MAX_REPAIRS`, default 2) |
| Tolerant parsing | Extracts the first JSON object, so code fences or leading prose are tolerated |
| Spinning in place | Identical repeated tool calls return a "you already did this" note |
| Budgets | `TESTPILOT_AGENT_MAX_STEPS` (8), `TESTPILOT_AGENT_TIMEOUT_SECONDS` (600); the model is told when it is on its last step |
| Small context windows | Observations capped (`TESTPILOT_AGENT_OBSERVATION_CHARS`), older observations compacted near `TESTPILOT_LLM_CONTEXT_TOKENS` |
| Large files | Source is inlined only below `TESTPILOT_AGENT_INLINE_SOURCE_LINES`; otherwise the agent navigates with tools |
| Auditability | Every step (thought, tool, arguments, observation, duration) is returned in `steps` |

## Verification

| Check | Outcome |
|---|---|
| Claimed line beyond end of file | **rejected**, confidence 0 |
| `evidence` not found verbatim anywhere (whitespace-insensitive; copied `12 \|` prefixes stripped) | **rejected**, confidence 0 |
| `evidence` found, but on a different line | line **corrected** (common off-by-N error) |
| Grounded, and a static finding of a compatible category overlaps | **corroborated**; confidence floored at 0.75 |
| Grounded, no static support | **plausible**; confidence capped at 0.6 |

Duplicate claims at the same verified line and category are merged, keeping the
most confident. Rejected claims stay in the report for auditing.

AI findings never affect the quality score or the `--fail-on` gate. Those
remain deterministic.

## Security

* **The source is untrusted and may contain prompt injection.** It is fenced in
  `<<<SOURCE … SOURCE>>>`, and the system prompt declares it and every tool
  observation to be data.
* **Tools are read-only.** They read the in-memory context only: no filesystem,
  network, subprocess or code execution, and arguments are strictly validated
  (`extra="forbid"`). So a hijacked model can at worst write a bad report, and the
  verifier rejects claims that are not grounded in the actual code. This is
  covered by `test_prompt_injection_cannot_fabricate_findings`.
* **There is no regex search.** `search_code` is literal, so a model-chosen
  pattern cannot cause a ReDoS.
* **Code stays on your machine.** `TESTPILOT_OLLAMA_BASE_URL` must resolve to a
  loopback/private/compose host unless `TESTPILOT_ALLOW_REMOTE_LLM=true`, and the
  HTTP client ignores `HTTP(S)_PROXY` environment variables.

## Testing status

The agent loop, tools, verifier, Ollama adapter and API are covered by tests
using a deterministic scripted model (`tests/support/scripted_llm.py`) and
`httpx.MockTransport` for the Ollama HTTP protocol.

**First live run** (`qwen2.5-coder:7b` on Windows, `examples/buggy_inventory.py`):
status `completed`, 8 steps, 7 tool calls, 2 claims. The hard-coded secret was
**corroborated**. A true claim about the bare `except: pass` was **wrongly
rejected**: the model quoted the two-line `except:` / `pass` as one line, and
verification compared line by line. The verifier now also matches evidence
against consecutive source lines joined together (at least 8 characters, and the
match must start on the anchored line). Regression tests cover both the fix and
fabricated variants that must still be rejected.

Observations from that run: the 7B model reported only 2 of the file's ~15
defects and reached its final step before finishing. Before treating AI review
quality as measured, the next step is an AI-precision/recall benchmark over
`benchmarks/` that compares verified claims with the labels.
