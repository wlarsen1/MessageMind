"""Request-local delivery; research never depends on HTTP or a browser."""
from contextlib import contextmanager
from contextvars import ContextVar

_delivery = ContextVar('answer_delivery', default=None)
STAGES = frozenset({'planning', 'searching', 'verifying'})


class AnswerCancelled(Exception):
    """Stop subsequent work after the consumer disconnects."""


@contextmanager
def delivering(callback, cancelled):
    token = _delivery.set((callback, cancelled))
    try:
        yield
    finally:
        _delivery.reset(token)


def streaming():
    return _delivery.get() is not None


def checkpoint():
    current = _delivery.get()
    if current and current[1]():
        raise AnswerCancelled()


def publish(event, data):
    checkpoint()
    current = _delivery.get()
    if current:
        current[0](event, data)


def progress(stage):
    if stage not in STAGES:
        raise ValueError('Unknown progress stage')
    publish('progress', {'stage': stage})
