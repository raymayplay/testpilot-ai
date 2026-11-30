"""Exception-handling defects."""

import json


def load(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except:  # expect: TP202
        return None


def quiet(fn):
    try:
        fn()
    except Exception:  # expect: TP203
        pass


def ordered(fn):
    try:
        return fn()
    except Exception:
        return "generic"
    except ValueError:  # expect: TP215
        return "value"


def ordered_tuple(fn):
    try:
        return fn()
    except (OSError, TypeError):
        return 1
    except FileNotFoundError:  # expect: TP215
        return 2


def finally_return(fn):
    try:
        return fn()
    finally:
        return None  # expect: TP212


def not_implemented():
    raise NotImplemented  # expect: TP217


# ----------------------------- clean near-misses ----------------------------- #
def ok_order(fn):
    try:
        return fn()
    except FileNotFoundError:
        return 1
    except OSError:
        return 2
    except Exception as exc:
        raise RuntimeError("wrapped") from exc


def ok_specific_pass(d, key):
    try:
        del d[key]
    except KeyError:
        pass


def ok_logged(fn, logger):
    try:
        fn()
    except Exception:
        logger.exception("failed")


def ok_not_implemented_error():
    raise NotImplementedError("subclass must implement")


def ok_return_not_implemented(other):
    if not isinstance(other, int):
        return NotImplemented
    return other
