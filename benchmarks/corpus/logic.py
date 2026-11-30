"""Logic defects that static analysis can prove."""

from dataclasses import dataclass, field


def append_to(item, bucket=[]):  # expect: TP201
    bucket.append(item)
    return bucket


def merge(a, b={}):  # expect: TP201
    return {**a, **b}


def is_default(name):
    return name is "default"  # expect: TP205


def check(order):
    assert (order.qty > 0, "qty must be positive")  # expect: TP206
    return order


def none_check(value):
    return value == None  # expect: TP204


def same(a):
    return a.total == a.total  # expect: TP208


RATES = {
    "gold": 0.2,
    "silver": 0.1,
    "gold": 0.25,  # expect: TP210
}


def debug_path():
    if 0:  # expect: TP209
        print("debug")


def prune(items):
    for item in items:
        if item.expired:
            items.remove(item)  # expect: TP216


def prune_dict(cache):
    for key in cache:
        if key.startswith("_"):
            del cache[key]  # expect: TP216


def area(w, h):
    return w * h


def area(w, h, d):  # expect: TP213
    return w * h * d


# ----------------------------- clean near-misses ----------------------------- #
@dataclass
class Basket:
    items: list = field(default_factory=list)


def ok_default(item, bucket=None):
    bucket = [] if bucket is None else bucket
    bucket.append(item)
    return bucket


def ok_none(value):
    return value is None


def ok_prune(items):
    for item in list(items):
        if item.expired:
            items.remove(item)


def ok_prune_copy(items):
    for item in items[:]:
        items.remove(item)


def ok_remove_then_break(items, target):
    for item in items:
        if item == target:
            items.remove(item)
            break


def ok_other_list(items, out):
    for item in items:
        out.append(item)


def ok_compare(a, b):
    return a.total == b.total


def ok_while_true(queue):
    while True:
        if queue.done():
            return queue


class Temperature:
    def __init__(self):
        self._c = 0

    @property
    def celsius(self):
        return self._c

    @celsius.setter
    def celsius(self, value):
        self._c = value
