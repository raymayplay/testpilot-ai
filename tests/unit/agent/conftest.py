"""Fixtures for agent tests: a real static report over a small buggy file."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.schemas.analysis import AnalysisOptions, StaticAnalysisRequest
from app.services.agent.context import ReviewContext
from app.services.static_analysis.engine import StaticAnalysisService

SOURCE = '''\
"""Inventory helpers."""


def average(values):
    total = 0
    for v in values:
        total += v
    return total / len(values)


def find(items, wanted):
    for i in range(len(items) + 1):
        if items[i] == wanted:
            return i
    return -1


class Cart:
    def __init__(self):
        self.items = []

    def remove_cheap(self, limit):
        for item in self.items:
            if item.price < limit:
                self.items.remove(item)
'''


def build_context(source: str = SOURCE, filename: str = "inventory.py") -> ReviewContext:
    service = StaticAnalysisService(Settings(_env_file=None))
    options = AnalysisOptions(enable_ruff=False, enable_pylint=False)
    report = service.analyze(
        StaticAnalysisRequest(filename=filename, source_code=source, options=options)
    )
    return ReviewContext.build(filename, source, report)


@pytest.fixture
def ctx() -> ReviewContext:
    return build_context()
