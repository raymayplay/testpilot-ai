#!/usr/bin/env bash
# Run the same quality gate as CI locally: lint, format check, tests + coverage.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> ruff check";   ruff check backend tests
echo "==> ruff format";  ruff format --check backend tests
echo "==> pytest";       pytest --cov --cov-report=term-missing --cov-fail-under=90 "$@"
