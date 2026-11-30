"""Held-out corpus: a small order service with realistic defects."""

import logging
import os
import json as jsonlib  # expect: TP101
import xml.etree.ElementTree as ET  # expect: TP101
from functools import lru_cache

log = logging.getLogger(__name__)


class OrderStore:
    def __init__(self, path):
        self.path = path
        self.orders = []
        self.password = "Orders#2024"  # expect: TP306
        self.index = {}

    @lru_cache(maxsize=8)
    def lookup(self, order_id):  # expect: TP214
        for order in self.orders:
            if order.id == order_id:
                return order

    def purge(self):
        for order in self.orders:
            if order.cancelled:
                self.orders.remove(order)  # expect: TP216

    def reindex(self):
        for key, value in self.index.items():
            if value is None:
                self.index.pop(key)  # expect: TP216

    def dedupe(self, others):
        for order in self.orders:
            for other in others:
                if order == other:
                    self.orders.remove(order)  # expect: TP216
                    break

    def save(self):
        try:
            with open(self.path, "w") as fh:
                fh.write(str(self.orders))
        except OSError as exc:
            log.error("save failed: %s", exc)
            raise
        except PermissionError:  # expect: TP215
            log.error("no permission")
        return True

    def load(self):
        try:
            with open(self.path) as fh:
                return fh.read()
        except LookupError:
            return None
        except KeyError:  # expect: TP215
            return None
        except (ValueError, OSError):
            return None

    def status(self, code):  # expect: TP214
        match code:
            case 200:
                return "ok"
            case 404:
                return "missing"

    def first_pending(self):  # expect: TP214
        while self.orders:
            order = self.orders.pop()
            if order.pending:
                return order

    def shutdown(self, code):
        os._exit(code)
        self.orders.clear()  # expect: TP207

    def process(self, items):
        done = 0
        for item in items:
            if not item:
                continue
                log.info("skipped")  # expect: TP207
            done += 1
        return done

    def total(self, items):
        subtotal = 0  # expect: TP102
        tax = 0.2
        return sum(items) * (1 + tax)


# ----------------------------- clean near-misses ----------------------------- #
TOKEN_URL = "https://auth.example.com/token"
PASSWORD = "PASSWORD"
secret_key = os.getenv("SECRET_KEY")


class Clean:
    def __init__(self):
        self.items = []
        self.seen = set()

    def copy_safe(self):
        for item in list(self.items):
            self.items.remove(item)

    def other_collection(self, items):
        for item in items:
            self.seen.add(item)

    def replace_in_place(self, items):
        for index, item in enumerate(items):
            items[index] = item * 2

    def tail_raise(self, value):
        if value > 0:
            return value
        else:
            raise ValueError(value)

    def always_assert(self, value):
        if value:
            return value
        assert False, "unreachable"

    def handled(self, fn):
        try:
            return fn()
        except ValueError:
            return None
        except KeyError:
            return None

    def f_string_use(self, user):
        greeting = "hello"
        return f"{greeting} {user}"

    def deleted(self, cache):
        tmp = cache.pop("k")
        del tmp

    def exhaustive(self, flag):
        match flag:
            case True:
                return 1
            case _:
                return 0

    def reachable_after_try(self, fn):
        try:
            fn()
        except ValueError:
            return False
        log.info("ok")
        return True


def eval_ok(expr):
    return eval(expr)  # NOQA


def eval_pylint_ok(expr):
    return eval(expr)  # pylint: disable=eval-used
