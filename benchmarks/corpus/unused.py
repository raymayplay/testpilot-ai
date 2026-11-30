"""Unused code, including scope subtleties."""

import os  # expect: TP101
import re
import typing
from collections import OrderedDict  # expect: TP101
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decimal import Decimal


def compute(values):
    total = 0
    count = len(values)  # expect: TP102
    for v in values:
        total += v
    return total


def outer():
    result = 10  # expect: TP102

    def inner():
        result = 5
        return result

    return inner


def handler(fn):
    try:
        fn()
    except ValueError as err:  # expect: TP102
        return None


def pattern(text):
    return re.match(r"\d+", text)


def annotated(x: "Decimal") -> "typing.Any":
    return x


# ----------------------------- clean near-misses ----------------------------- #
def ok_closure():
    counter = 0

    def bump():
        nonlocal counter
        counter += 1
        return counter

    return bump


def ok_closure_read():
    prefix = "id-"

    def make(n):
        return prefix + str(n)

    return make


def ok_unpack(pair):
    first, _second = pair
    return first


def ok_underscore():
    _unused = compute([1])


def ok_except_used(fn):
    try:
        return fn()
    except ValueError as err:
        return str(err)


def ok_locals():
    name = "x"
    return "{name}".format(**locals())
