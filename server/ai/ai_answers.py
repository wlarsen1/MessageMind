"""Authenticated answer endpoint: validate requests and select the answer pipeline."""
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import jsonify, request
from server.planning.followup_context import validated_history
from server.planning.request_state import InvalidRequestState
from server.planning.request_plan import InvalidRequestPlan
from server.retrieval.top_contacts_router import route_top_contacts, is_calculation_followup
from server.retrieval.rank_followup_router import route_rank_followup
from server.retrieval.statistics_router import route_statistics
from server.retrieval.message_extrema_router import route_extrema
from server.retrieval.chat_overview_router import route_chat_overview
from server.retrieval.word_mentions_router import route_word_mentions
from server.ai.legacy_answers import answer_legacy

RESEARCH_MODEL = os.getenv('MM_RESEARCH_MODEL','gpt-4.1')

def register_answer(app, allowed, rest, request_json, embedding_request, safe_error, tool_answer=None):
    @app.post("/api/assistant/answer")
    def answer_with_sources():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        d = request.get_json(silent=True)
        if not isinstance(d, dict) or d.get("consent") is not True:
            return jsonify(error="Explicitly approve sending your question and retrieved message excerpts to OpenAI"), 400
        q = d.get("question")
        contact = d.get("contact", "")
        if not isinstance(q, str) or not 3 <= len(q.strip()) <= 500:
            return jsonify(error="Question must be 3–500 characters"), 400
        if not isinstance(contact, str) or len(contact) > 100:
            return jsonify(error="Invalid contact filter"), 400
        q, contact = q.strip(), contact.strip()
        try:
            history = validated_history(d.get("history"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        tzname = d.get("timezone", "UTC")
        try:
            tz = ZoneInfo(tzname) if isinstance(tzname, str) and len(tzname) <= 64 else ZoneInfo("UTC")
        except ZoneInfoNotFoundError:
            tz = ZoneInfo("UTC")

        # Existing complete-database calculations have their own verified
        # outputs and selection UI. General message research uses the tool loop.
        calculation = any((
            route_top_contacts(q), route_rank_followup(q, history),
            route_statistics(q), route_extrema(q),
            route_chat_overview(q), route_word_mentions(q),
            is_calculation_followup(q),
        )) if tool_answer else False
        if (tool_answer and os.getenv("MM_AI_TOOL_WORKFLOW", "1") != "0"
                and "rank_selected" not in d and not calculation):
            selected_key = d.get("selected_contact_key")
            if selected_key is not None and (
                not isinstance(selected_key, str) or len(selected_key)>250
                or not selected_key.startswith(("phone:", "email:", "thread:"))
            ):
                return jsonify(error="Invalid contact selection"), 400
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                return jsonify(error="OpenAI API key not configured in Render"), 503
            if request.accept_mimetypes.best == 'text/event-stream':
                from server.ai.answer_stream import stream_answer
                return stream_answer(lambda: tool_answer(q, history, tz, rest, request_json,
                    embedding_request, api_key, RESEARCH_MODEL, contact_filter=contact,
                    selected_key=selected_key), app.logger)
            try:
                outcome = tool_answer(q, history, tz, rest, request_json, embedding_request,
                                      api_key, RESEARCH_MODEL, contact_filter=contact,
                                      selected_key=selected_key)
                return jsonify(**outcome)
            except InvalidRequestState as error:
                from server.observability.search_trace import error_trace
                return jsonify(error=str(error),**error_trace(error)),400
            except InvalidRequestPlan as error:
                from server.observability.search_trace import error_trace
                app.logger.warning('request_plan_invalid stage=%s',error.code)
                return jsonify(error="I couldn't interpret that request reliably. Please specify the person, "
                                     "conversation type, or time period you want me to search.",plan_error=error.code,**error_trace(error)),422
            except (ValueError, TypeError, KeyError, IndexError, RuntimeError) as error:
                from server.observability.search_trace import error_trace
                from server.infrastructure.upstream_errors import public_failure
                app.logger.warning("message_tool_workflow_unavailable")
                failure=public_failure(error)
                if failure:
                    return jsonify(error=failure['message'],**failure,**error_trace(error)),503
                return jsonify(error="The message investigation could not be completed. "
                                     "Please retry your question.",**error_trace(error)), 503

        return answer_legacy(app, rest, request_json, embedding_request, safe_error,
                             q, contact, history, tz, d)
