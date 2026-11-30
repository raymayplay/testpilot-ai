"""Accuracy benchmark for the static analysis engine.

A *corpus* is a directory of Python files where each real defect is labelled
with a trailing comment on the line the finding must be anchored to::

    return value == None  # expect: TP204
    import os  # expect: TP101, TP999

Every *native* finding (TPxxx, including external findings that merge into a
native canonical rule) is compared with those labels on ``(rule_id, line)``:

* labelled and reported     → true positive
* reported but not labelled → false positive (clean near-miss code is the point)
* labelled but not reported → false negative

External-only findings (e.g. Ruff ``B904``) are not labelled and therefore not
scored; the benchmark measures TestPilot's own rule set.

Usage::

    testpilot-benchmark benchmarks/corpus
    testpilot-benchmark benchmarks/corpus --full --min-precision 0.95 --min-recall 0.9
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tokenize
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.core.config import Settings
from app.schemas.analysis import AnalysisOptions, StaticAnalysisRequest
from app.services.static_analysis.engine import StaticAnalysisService
from app.services.static_analysis.rules import NATIVE_RULES

_EXPECT = re.compile(r"expect:\s*((?:TP\d{3}\s*,?\s*)+)")
_CANONICAL_TO_NATIVE = {spec.canonical: rule_id for rule_id, spec in NATIVE_RULES.items()}

Label = tuple[str, str, int]  # (file, rule_id, line)


def parse_expectations(source: str, filename: str) -> set[Label]:
    """Extract ``# expect: TPxxx`` labels from comments (never from strings)."""
    labels: set[Label] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        match = _EXPECT.search(token.string)
        if match:
            for rule_id in re.findall(r"TP\d{3}", match.group(1)):
                labels.add((filename, rule_id, token.start[0]))
    return labels


@dataclass(slots=True)
class RuleScore:
    """Confusion counts and derived metrics for one rule (or overall)."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        """TP / (TP + FP); 1.0 when nothing was reported."""
        reported = self.tp + self.fp
        return self.tp / reported if reported else 1.0

    @property
    def recall(self) -> float:
        """TP / (TP + FN); 1.0 when nothing was expected."""
        expected = self.tp + self.fn
        return self.tp / expected if expected else 1.0

    @property
    def f1(self) -> float:
        """Harmonic mean of precision and recall."""
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


@dataclass(slots=True)
class BenchmarkResult:
    """Outcome of one benchmark run."""

    mode: str
    files: int
    overall: RuleScore
    per_rule: dict[str, RuleScore]
    false_positives: list[Label] = field(default_factory=list)
    false_negatives: list[Label] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """JSON-serialisable representation including derived metrics."""

        def score(s: RuleScore) -> dict[str, float | int]:
            return {
                **asdict(s),
                "precision": round(s.precision, 4),
                "recall": round(s.recall, 4),
                "f1": round(s.f1, 4),
            }

        return {
            "mode": self.mode,
            "files": self.files,
            "overall": score(self.overall),
            "per_rule": {k: score(v) for k, v in sorted(self.per_rule.items())},
            "false_positives": [list(x) for x in self.false_positives],
            "false_negatives": [list(x) for x in self.false_negatives],
        }


def reported_labels(service: StaticAnalysisService, path: Path, full: bool) -> set[Label]:
    """Run the analyser on ``path`` and return native ``(file, rule, line)`` triples."""
    request = StaticAnalysisRequest(
        filename=path.name,
        source_code=path.read_text(encoding="utf-8"),
        options=AnalysisOptions(enable_ruff=full, enable_pylint=full),
    )
    report = service.analyze(request)
    labels: set[Label] = set()
    for finding in report.findings:
        native_id = _CANONICAL_TO_NATIVE.get(finding.canonical_rule)
        if native_id is not None:
            labels.add((path.name, native_id, finding.line))
    return labels


def score(expected: set[Label], reported: set[Label]) -> tuple[RuleScore, dict[str, RuleScore]]:
    """Compute overall and per-rule confusion counts."""
    per_rule: dict[str, RuleScore] = {}
    for label in expected | reported:
        bucket = per_rule.setdefault(label[1], RuleScore())
        if label in expected and label in reported:
            bucket.tp += 1
        elif label in reported:
            bucket.fp += 1
        else:
            bucket.fn += 1
    totals = Counter[str]()
    for s in per_rule.values():
        totals.update({"tp": s.tp, "fp": s.fp, "fn": s.fn})
    return RuleScore(totals["tp"], totals["fp"], totals["fn"]), per_rule


def run_benchmark(
    corpus: Path, *, full: bool = False, settings: Settings | None = None
) -> BenchmarkResult:
    """Evaluate every ``*.py`` file in ``corpus``."""
    service = StaticAnalysisService(settings or Settings(_env_file=None))
    files = sorted(corpus.glob("*.py"))
    expected: set[Label] = set()
    reported: set[Label] = set()
    for path in files:
        expected |= parse_expectations(path.read_text(encoding="utf-8"), path.name)
        reported |= reported_labels(service, path, full)
    overall, per_rule = score(expected, reported)
    return BenchmarkResult(
        mode="full (native + ruff + pylint)" if full else "native",
        files=len(files),
        overall=overall,
        per_rule=per_rule,
        false_positives=sorted(reported - expected),
        false_negatives=sorted(expected - reported),
    )


def render(result: BenchmarkResult) -> str:
    """Human-readable benchmark table."""
    o = result.overall
    lines = [
        f"TestPilot accuracy benchmark — mode: {result.mode}, files: {result.files}",
        f"{'rule':<8}{'TP':>4}{'FP':>4}{'FN':>4}{'prec':>8}{'recall':>8}{'F1':>7}",
    ]
    for rule_id, s in sorted(result.per_rule.items()):
        lines.append(
            f"{rule_id:<8}{s.tp:>4}{s.fp:>4}{s.fn:>4}{s.precision:>8.2f}{s.recall:>8.2f}{s.f1:>7.2f}"
        )
    lines.append(
        f"{'TOTAL':<8}{o.tp:>4}{o.fp:>4}{o.fn:>4}{o.precision:>8.3f}{o.recall:>8.3f}{o.f1:>7.3f}"
    )
    lines += [f"  FP {f}:{line} {rule}" for f, rule, line in result.false_positives]
    lines += [f"  FN {f}:{line} {rule}" for f, rule, line in result.false_negatives]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="testpilot-benchmark", description=__doc__.split("\n")[0])
    parser.add_argument("corpus", type=Path, nargs="?", default=Path("benchmarks/corpus"))
    parser.add_argument("--full", action="store_true", help="also run Ruff and Pylint")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--min-precision", type=float, default=None)
    parser.add_argument("--min-recall", type=float, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; exit 1 if a ``--min-*`` gate is not met."""
    args = _parser().parse_args(argv)
    if not args.corpus.is_dir():
        print(f"error: corpus directory not found: {args.corpus}", file=sys.stderr)
        return 2
    result = run_benchmark(args.corpus, full=args.full)
    print(json.dumps(result.to_dict(), indent=2) if args.json else render(result))
    gates: Iterable[tuple[float | None, float, str]] = (
        (args.min_precision, result.overall.precision, "precision"),
        (args.min_recall, result.overall.recall, "recall"),
    )
    failed = [name for floor, value, name in gates if floor is not None and value < floor]
    for name in failed:
        print(f"error: {name} below the required minimum", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
