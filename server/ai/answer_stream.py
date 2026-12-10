"""Bounded SSE adapter. Authentication and input checks precede this boundary."""
import json
from queue import Queue, Empty, Full
from threading import Event, Thread, BoundedSemaphore
from time import monotonic
from flask import Response, jsonify
from server.ai.answer_events import delivering, AnswerCancelled
from server.planning.request_state import InvalidRequestState
from server.planning.request_plan import InvalidRequestPlan
from server.observability.search_trace import error_trace
from server.infrastructure.upstream_errors import public_failure

_slots = BoundedSemaphore(2)


def stream_answer(investigate, logger):
    if not _slots.acquire(blocking=False):
        return jsonify(error='MessageMind is busy. Please retry shortly.'), 503
    queue, cancelled = Queue(maxsize=12), Event()
    deadline = monotonic() + 110

    def stopped():
        return cancelled.is_set() or monotonic() >= deadline

    def emit(event, data):
        while not stopped():
            try:
                queue.put((event, data), timeout=.2)
                return
            except Full:
                continue
        raise AnswerCancelled()

    def work():
        try:
            with delivering(emit, stopped):
                result = investigate()
                emit('complete', {'response': result})
        except AnswerCancelled:
            pass
        except (InvalidRequestState, InvalidRequestPlan) as error:
            code = 'context_expired' if isinstance(error, InvalidRequestState) else 'plan_invalid'
            try:
                emit('error', {'code':code, **error_trace(error)})
            except AnswerCancelled:
                pass
        except Exception as error:
            # Never log exception bodies, model output, message content or keys.
            logger.warning('message_stream_unavailable')
            try:
                emit('error', {'message': 'The message investigation could not be completed. Please retry your question.',
                               **public_failure(error),
                               **error_trace(error)})
            except AnswerCancelled:
                pass
        finally:
            _slots.release()

    worker = Thread(target=work, daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _slots.release()
        return jsonify(error='MessageMind is busy. Please retry shortly.'), 503

    def events():
        try:
            while not stopped():
                try:
                    event, data = queue.get(timeout=5)
                except Empty:
                    yield ': keepalive\n\n'
                    continue
                yield 'event: ' + event + '\ndata: ' + json.dumps(data, ensure_ascii=False) + '\n\n'
                if event in {'complete', 'error'}:
                    return
        finally:
            cancelled.set()

    response = Response(events(), mimetype='text/event-stream', headers={
        'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no',
    })
    response.call_on_close(cancelled.set)
    return response
