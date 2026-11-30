"""Findings the author explicitly suppressed must not be reported."""

import os  # noqa: F401
import sys  # noqa
import json  # testpilot: ignore[TP101]
import csv  # pylint: disable=unused-import
import shutil  # expect: TP101
import glob  # noqa: E501  # expect: TP101


def risky(expr):
    return eval(expr)  # testpilot: ignore


def risky2(expr):
    return eval(expr)  # testpilot: ignore[TP302]  # expect: TP301


def text_mentions_noqa():
    return "# noqa"
