"""Read-only owner-only conversation viewer for MessageMind message citations.

Does not call OpenAI or expose messages without the existing owner JWT.
The Supabase RPC anchors and paginates using message GUIDs server-side.
"""
import re
from flask import jsonify, request

GUID = re.compile(r"^[^\x00-\x1f\x7f]{1,250}$")
MODES = {"around", "older", "newer"}
PAGE_SIZE = 15

def register_conversation_viewer(app, allowed, rest):
    @app.post("/api/conversation/page")
    def conversation_page():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Invalid request"), 400
        anchor = data.get("anchor_guid")
        mode = data.get("mode", "around")
        cursor = data.get("cursor_guid")
        if not isinstance(anchor, str) or not GUID.fullmatch(anchor):
            return jsonify(error="Invalid message reference"), 400
        if mode not in MODES:
            return jsonify(error="Invalid paging direction"), 400
        if mode == "around":
            cursor = None
        elif not isinstance(cursor, str) or not GUID.fullmatch(cursor):
            return jsonify(error="A valid page cursor is required"), 400

        try:
            rows = rest("rpc/mm_conversation_page", "POST", {
                "p_anchor_guid": anchor, "p_mode": mode,
                "p_cursor_guid": cursor, "p_page_size": PAGE_SIZE
            }) or []
        except (ValueError, TypeError, KeyError) as e:
            # Avoid logging SQL response bodies, message text or API keys.
            import re as _re
            from flask import current_app
            status = _re.search(r"Upstream request failed: (\d{3})", str(e))
            current_app.logger.warning("conversation_viewer rpc_http=%s",
                                       status.group(1) if status else "unknown")
            return jsonify(error="Conversation lookup failed. Check that conversation_viewer_schema.sql was applied in Supabase."), 503

        if not isinstance(rows, list):
            return jsonify(error="Unexpected conversation response"), 503
        if mode == "around" and not any(r.get("guid") == anchor for r in rows if isinstance(r, dict)):
            return jsonify(error="The cited message was not found in the database"), 404

        safe_rows = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("guid"), str):
                continue
            safe_rows.append({
                "guid": row["guid"],
                "timestamp": row.get("timestamp"),
                "direction": row.get("direction"),
                "sender": row.get("sender"),
                "contact_name": row.get("contact_name"),
                "conversation": row.get("conversation"),
                "body": row.get("body"),
                "is_anchor": row["guid"] == anchor
            })
        return jsonify(messages=safe_rows,
                       mode=mode, anchor_guid=anchor, page_size=PAGE_SIZE,
                       more_possible=len(safe_rows) >= PAGE_SIZE if mode != "around"
                       else len(safe_rows) >= 2 * PAGE_SIZE + 1,
                       notice="Read-only messages from the same conversation label; names may not uniquely identify a chat.")
