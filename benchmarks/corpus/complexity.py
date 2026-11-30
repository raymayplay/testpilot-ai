"""Complexity hot-spots."""


def route(method, path, user, admin, beta, region):  # expect: TP401
    if method == "GET":
        if path == "/":
            return "home"
        elif path == "/admin" and admin:
            return "admin"
        elif path.startswith("/beta") and (beta or admin):
            return "beta"
    elif method == "POST":
        if user and region == "EU":
            return "eu-post"
        elif user or admin:
            return "post"
    elif method in ("PUT", "PATCH") and user:
        return "update"
    return "404"


def configure(a, b, c, d, e, f, g, h):  # expect: TP402
    return a + b + c + d + e + f + g + h


def nested(grid):  # expect: TP403
    for row in grid:
        for cell in row:
            if cell:
                with cell.lock:
                    if cell.dirty:
                        cell.flush()


# ----------------------------- clean near-misses ----------------------------- #
def ok_flat(items):
    return [i for i in items if i]


class Builder:
    def ok_method_args(self, a, b, c, d, e, f):
        return (self, a, b, c, d, e, f)


def ok_elif_chain(x):
    if x == 1:
        return "a"
    elif x == 2:
        return "b"
    elif x == 3:
        return "c"
    elif x == 4:
        return "d"
    return "z"
