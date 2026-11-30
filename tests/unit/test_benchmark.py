"""Benchmark harness tests and the accuracy regression gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.evaluation.benchmark import (
    RuleScore,
    main,
    parse_expectations,
    render,
    run_benchmark,
    score,
)

ROOT = Path(__file__).resolve().parents[2]
CORPORA = [ROOT / "benchmarks" / "corpus", ROOT / "benchmarks" / "holdout"]

# Regression floors. Raise these as the analyser improves; never lower them
# to make a change pass. Measured values at the time of writing are 1.0 / 1.0.
MIN_PRECISION = 0.95
MIN_RECALL = 0.95


def test_parse_expectations_reads_comments_only() -> None:
    source = 'x = "# expect: TP999"\nimport os  # expect: TP101, TP102\n'
    assert parse_expectations(source, "a.py") == {("a.py", "TP101", 2), ("a.py", "TP102", 2)}


def test_score_counts() -> None:
    expected = {("a", "TP1", 1), ("a", "TP1", 2)}
    reported = {("a", "TP1", 1), ("a", "TP2", 5)}
    overall, per_rule = score(expected, reported)
    assert (overall.tp, overall.fp, overall.fn) == (1, 1, 1)
    assert per_rule["TP1"].recall == 0.5
    assert per_rule["TP2"].precision == 0.0


def test_rule_score_edge_cases() -> None:
    empty = RuleScore()
    assert (empty.precision, empty.recall) == (1.0, 1.0)
    assert RuleScore(tp=0, fp=1, fn=1).f1 == 0.0


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_native_accuracy_regression_gate(corpus: Path) -> None:
    result = run_benchmark(corpus)
    details = render(result)
    assert result.overall.precision >= MIN_PRECISION, details
    assert result.overall.recall >= MIN_RECALL, details


@pytest.mark.integration
@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_full_pipeline_accuracy_regression_gate(corpus: Path) -> None:
    result = run_benchmark(corpus, full=True)
    details = render(result)
    assert result.overall.precision >= MIN_PRECISION, details
    assert result.overall.recall >= MIN_RECALL, details


def test_cli_gate_and_json(capsys) -> None:
    corpus = str(CORPORA[1])
    assert main([corpus, "--min-precision", "0.9", "--min-recall", "0.9"]) == 0
    assert main([corpus, "--json"]) == 0
    assert '"precision"' in capsys.readouterr().out
    assert main([corpus, "--min-recall", "1.01"]) == 1
    assert main(["/nonexistent/corpus"]) == 2
