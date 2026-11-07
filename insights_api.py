"""Authenticated, read-only analytics endpoint for MessageMind.

All aggregation happens inside Supabase. OpenAI is never called; the
browser receives only message counts, time buckets, labels and words.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import jsonify, request, current_app

ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

def parse_filters(payload):
    if not isinstance(payload,dict):
        raise ValueError("Expected JSON object")
    contact = payload.get("contact","")
    if not isinstance(contact,str) or len(contact)>100 or any(ord(ch)<32 for ch in contact):
        raise ValueError("Contact filter must be at most 100 characters")
    contact = contact.strip()

    tzname = payload.get("timezone","UTC")
    if not isinstance(tzname,str) or not 1<=len(tzname)<=80:
        raise ValueError("Invalid timezone")
    try:
        zone = ZoneInfo(tzname)
    except (ValueError,KeyError,ZoneInfoNotFoundError):
        raise ValueError("Unknown timezone") from None

    def day(name):
        value=payload.get(name)
        if value is None or value=="":
            return None
        if not isinstance(value,str) or not ISO_DAY.fullmatch(value):
            raise ValueError(name+" must be YYYY-MM-DD")
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError("Invalid "+name+" date") from None

    start=day("start_date")
    end=day("end_date")
    if start and end and end<start:
        raise ValueError("End date must be on or after start date")

    def iso_utc(d):
        return datetime.combine(d,time.min,tzinfo=zone).astimezone(timezone.utc).isoformat()

    return {
        "p_start":iso_utc(start) if start else None,
        # End is inclusive to the user, exclusive to SQL, DST-aware.
        "p_end":iso_utc(end+timedelta(days=1)) if end else None,
        "p_contact":contact or None,
        "p_timezone":tzname,
    }

def register_insights(app,allowed,rest):
    @app.post("/api/insights")
    def message_insights():
        if not allowed():
            return jsonify(error="Unauthorized"),401
        try:
            filters=parse_filters(request.get_json(silent=True))
        except (ValueError,OverflowError) as exc:
            return jsonify(error=str(exc)),400

        try:
            data=rest("rpc/mm_insights_dashboard","POST",filters)
        except (ValueError,TypeError,KeyError) as exc:
            # No raw SQL errors or message bodies in client response or logs.
            code=re.search(r"Upstream request failed: (\d{3})",str(exc))
            current_app.logger.warning(
                "insights_rpc_failed upstream_http=%s",
                code.group(1) if code else "unknown"
            )
            return jsonify(error="Insights unavailable. Run insights_schema.sql in Supabase SQL Editor, then refresh."),503

        if not isinstance(data,dict):
            return jsonify(error="Unexpected insights response; verify SQL function."),503
        required=("total","sent","received","monthly","top_chats","top_words_all","top_words_meaningful")
        if any(key not in data for key in required):
            return jsonify(error="Incomplete insights response; verify SQL function."),503
        try:
            # Explicitly return only expected aggregate fields, never arbitrary
            # database payload keys, GUIDs, or raw message bodies.
            result={
                "total":max(0,int(data["total"])),
                "sent":max(0,int(data["sent"])),
                "received":max(0,int(data["received"])),
                "first_message":data.get("first_message"),
                "last_message":data.get("last_message"),
                "monthly":[{
                    "month":str(row["month"])[:7],
                    "total":max(0,int(row["total"])),
                    "sent":max(0,int(row["sent"])),
                    "received":max(0,int(row["received"]))
                } for row in data["monthly"][:240]],
                "top_chats":[{
                    "label":str(row["label"])[:160],
                    "total":max(0,int(row["total"])),
                    "sent":max(0,int(row["sent"])),
                    "received":max(0,int(row["received"]))
                } for row in data["top_chats"][:12]],
                "top_words_all":[{
                    "word":str(row["word"])[:32],
                    "count":max(0,int(row["count"]))
                } for row in data["top_words_all"][:15]],
                "top_words_meaningful":[{
                    "word":str(row["word"])[:32],
                    "count":max(0,int(row["count"]))
                } for row in data["top_words_meaningful"][:15]],
                "filters":{
                    "contact":filters["p_contact"] or "",
                    "start_date":request.json.get("start_date") or "",
                    "end_date":request.json.get("end_date") or "",
                    "timezone":filters["p_timezone"]
                }
            }
        except (TypeError,ValueError,KeyError,AttributeError):
            return jsonify(error="Invalid insights response; verify SQL function."),503
        return jsonify(**result)
