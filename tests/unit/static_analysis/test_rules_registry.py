"""Consistency tests for the canonical rule registry."""

from __future__ import annotations

import pytest

from app.services.static_analysis.rules import (
    NATIVE_RULES,
    PYLINT_CANONICAL,
    RUFF_CANONICAL,
    canonical_for_pylint,
    canonical_for_ruff,
    spec_for_canonical,
)


def test_native_canonical_keys_are_unique() -> None:
    keys = [spec.canonical for spec in NATIVE_RULES.values()]
    assert len(keys) == len(set(keys))


def test_every_native_rule_has_a_suggestion() -> None:
    assert all(spec.suggestion for spec in NATIVE_RULES.values())


@pytest.mark.parametrize("code", [None, "invalid-syntax", "E999"])
def test_ruff_syntax_codes_map_to_syntax_error(code: str | None) -> None:
    assert canonical_for_ruff(code) == "syntax-error"


def test_unknown_codes_get_tool_prefixed_keys() -> None:
    assert canonical_for_ruff("B904") == "ruff:B904"
    assert canonical_for_pylint("no-member") == "pylint:no-member"


def test_external_mappings_reference_known_or_external_keys() -> None:
    native = {spec.canonical for spec in NATIVE_RULES.values()}
    external_only = {"subprocess-run-without-check", "undefined-name", "useless-else-on-loop"}
    for canonical in [*RUFF_CANONICAL.values(), *PYLINT_CANONICAL.values()]:
        assert canonical in native | external_only, canonical


def test_spec_lookup() -> None:
    spec = spec_for_canonical("unused-import")
    assert spec is not None
    assert spec_for_canonical("ruff:B904") is None
