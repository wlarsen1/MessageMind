"""Propagate the assistant request deadline to every upstream HTTP call."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline = ContextVar("message_upstream_deadline", default=None)


@contextmanager
def upstream_budget(seconds):
    token = _deadline.set(monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def upstream_timeout(default=30):
    from server.ai.answer_events import checkpoint
    checkpoint()
    deadline = _deadline.get()
    if deadline is None:
        return default
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ValueError("The message investigation exceeded its time budget")
    return min(default, remaining)
