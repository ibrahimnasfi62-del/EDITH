"""The jobs EDITH is in the middle of, shown on the bar while you wait. Each one appears when it starts and goes when it ends."""
import contextlib

_SHORT = {"Finding pictures": "Pictures", "Finding file": "Finding", "Searching files": "Files"}
_ACTIVE = {}          # one entry per running job; several can run at once


@contextlib.contextmanager
def doing(label):
    """Use as `with doing("Reading file"):` or as a decorator on the function that does the job."""
    token = object()
    _ACTIVE[token] = label
    try:
        yield
    finally:
        _ACTIVE.pop(token, None)


def clear():
    _ACTIVE.clear()


def text():
    jobs = list(dict.fromkeys(list(_ACTIVE.values())))
    if len(jobs) > 1:                        # keep them all on the bar: "Finding pictures" -> "Pictures", "Reading file" -> "Reading"
        jobs = list(dict.fromkeys(_SHORT.get(j, j.split()[0]) for j in jobs))[:3]
    return " \u00b7 ".join(jobs)
