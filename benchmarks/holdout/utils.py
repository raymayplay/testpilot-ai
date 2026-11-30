"""Held-out corpus: utility helpers."""

import re
import subprocess


def parse(text, cache={}):  # expect: TP201
    if text in cache:
        return cache[text]
    result = re.findall(r"\w+", text)
    cache[text] = result
    return result


def run(cmd):
    out = subprocess.check_output(cmd, shell=True)  # expect: TP303
    return out


def compare(a, b):
    if a.id is 0:  # expect: TP205
        return False
    return a != None  # expect: TP204


def to_int(value):  # expect: TP214
    try:
        return int(value)
    except Exception:  # expect: TP203
        pass  # placeholder
    finally:
        print("converted")


def bucket(n):
    if n < 10:
        return "small"
    elif n < 100:
        return "medium"
    else:
        return "large"
    return "unknown"  # expect: TP207


def retry(fn, attempts):
    for _ in range(attempts):
        try:
            return fn()
        except TimeoutError:
            continue
    raise RuntimeError("exhausted")


def unimplemented():
    raise NotImplemented("todo")  # expect: TP217


def keys_upper(mapping):
    return {k.upper(): v for k, v in mapping.items()}
