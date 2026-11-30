# Measuring Accuracy

TestPilot reports precision and recall for its own rule set against labelled
code, so changes to rules are judged by numbers rather than impressions.

```bash
testpilot-benchmark benchmarks/corpus            # native rules only (fast)
```

```bash
testpilot-benchmark benchmarks/holdout --full    # native + Ruff + Pylint merged
```

## How labelling works

Each real defect carries a trailing comment on the line where the finding must
be anchored:

```python
return value == None  # expect: TP204
```

Each corpus file also contains a *clean near-miss* section: correct code that
superficially resembles a defect (iterating a copy while mutating, `return None`
paths, placeholder secrets, …). Any native finding there is a false positive.
Scoring is on exact `(rule, line)` pairs:

| | Labelled | Not labelled |
|---|---|---|
| **Reported** | true positive | false positive |
| **Not reported** | false negative | — |

## Results

| Corpus | Mode | Precision | Recall | F1 | Labelled defects |
|---|---|---|---|---|---|
| `corpus` (before this work) | native | 0.795 | 0.705 | 0.747 | 44 |
| `corpus` (before this work) | full | 0.767 | 0.750 | 0.759 | 44 |
| `corpus` | native | 1.000 | 1.000 | 1.000 | 44 |
| `corpus` | full | 1.000 | 1.000 | 1.000 | 44 |
| `holdout` | native | 1.000 | 1.000 | 1.000 | 22 |
| `holdout` | full | 1.000 | 1.000 | 1.000 | 22 |

What changed the numbers:

| Change | Effect |
|---|---|
| Control-flow analysis (`flow.py`) for TP207 | +5 TP: code after if/else-return, `sys.exit()`, `while True`, `try` whose paths all exit, exhaustive `match` |
| New TP214–TP217 | +7 TP: inconsistent return, shadowed `except`, mutation during iteration, `raise NotImplemented` |
| Scope-aware TP102 | +1 TP: an outer variable masked by an inner function's own binding |
| Inline suppressions | −5 FP: `# noqa`, `# pylint: disable=`, `# testpilot: ignore[...]` |
| Placeholder-aware TP306 | −3 FP: `${TOKEN}`, `<your-token-here>`, `TOKEN = "token"` |
| Span-overlap merging | −1 FP (full mode): Pylint anchors duplicate keys on the `{` line |
| Native-authoritative rules | −3 FP (full mode): Ruff `S105` on `TOKEN_URL`/label constants, Pylint `R1710` on `return None` |

## Caveats

* **These corpora are small (66 labelled defects) and were written by the
  same author as the rules.** `corpus` was written to expose known weaknesses
  and then used to drive the fixes, so its post-fix score is optimistic by
  construction. `holdout` was written after the fixes and scored once
  without changing any rule logic. Two labels were added before that run
  for defects the author had overlooked while writing it. It is a better
  estimate, but it is still not independent.
* A perfect score on a small corpus does not mean perfect accuracy. Treat
  these numbers as a **regression floor**: `tests/unit/test_benchmark.py`
  fails CI if precision or recall drops below 0.95 on either corpus.
* Recall is only measured for TestPilot's own rules. Defect classes no rule
  targets (e.g. most algorithmic bugs) are out of scope for static analysis;
  the agentic review and generated tests (Milestones 4–5) address those.
* Recommended next step: score against an external labelled dataset (for
  example, bug-fix commits mined from open-source projects) to get an
  unbiased estimate.

## Adding cases

Add realistic code to a corpus file with `# expect:` labels, plus near-miss
clean code for the same pattern. If the benchmark then disagrees, decide
whether **the label or the rule** is wrong. In this round, three "clean"
examples turned out to contain genuine inconsistent-return bugs, and Pylint
independently confirmed one of them. Fix labels only when the code really is
defective.
