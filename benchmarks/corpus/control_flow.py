"""Control-flow defects: unreachable code and functions that fall off the end."""

import sys


def sign(x):
    if x > 0:
        return 1
    else:
        return -1
    print("never")  # expect: TP207


def fail_fast(code):
    sys.exit(code)
    cleanup()  # expect: TP207


def loop_forever(queue):
    while True:
        queue.process()
    queue.close()  # expect: TP207


def handled(op):
    try:
        return op()
    except ValueError:
        raise
    finally:
        log("done")
    log("after")  # expect: TP207


def parse_level(name):  # expect: TP214
    if name == "high":
        return 3
    elif name == "medium":
        return 2


def lookup(table, key):  # expect: TP214
    for k, v in table:
        if k == key:
            return v


def dispatch(kind):
    match kind:
        case "a":
            return 1
        case _:
            return 0
    return -1  # expect: TP207


# ----------------------------- clean near-misses ----------------------------- #
def ok_sign(x):
    if x > 0:
        return 1
    return -1


def ok_loop(queue):
    while True:
        if queue.empty():
            break
        queue.process()
    queue.close()


def ok_guard(items):
    if not items:
        return None
    return items[0]


def ok_procedure(items):
    for item in items:
        if item:
            return
    log("no item")


def ok_raise_at_end(x):
    if x:
        return x
    raise ValueError("missing")


def ok_generator(n):
    if n:
        yield n
    return


def ok_conditional_exit(code):
    if code:
        sys.exit(code)
    log("continuing")


def ok_try_else(op):
    try:
        value = op()
    except KeyError:
        return None
    else:
        return value


def ok_abstract(self):
    raise NotImplementedError


def log(msg):
    print(msg)


def cleanup():
    pass
