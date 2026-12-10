"""Authenticated, read-only analytics endpoint for MessageMind.

All aggregation happens inside Supabase. OpenAI is never called; the
browser receives only message counts, time buckets, labels and words.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import jsonify, request, current_app

from server.contacts.contact_resolution import resolve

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

def conversation_scope(payload):
    scope = payload.get("conversation_type", "all")
    if scope not in ("all", "direct"):
        raise ValueError("Choose All chats or One-to-one only")
    return scope


class UnverifiedContact(ValueError):
    pass


def resolve_insights_contacts(rest, names):
    identities = {}
    for field, name in names.items():
        if not name:
            continue
        contact, _ = resolve(rest, name)
        identity = contact.get("address") if contact else None
        if not isinstance(identity, str) or not identity.startswith(("phone:", "email:")):
            raise UnverifiedContact(f'Could not verify one contact for “{name}”. Try their full name, phone number, or email.')
        identities[field] = identity
    return identities


def register_insights(app,allowed,rest):
    @app.post("/api/insights")
    def message_insights():
        if not allowed():
            return jsonify(error="Unauthorized"),401
        try:
            payload=request.get_json(silent=True)
            filters=parse_filters(payload)
            scope=conversation_scope(payload)
        except (ValueError,OverflowError) as exc:
            return jsonify(error=str(exc)),400

        args = dict(filters)
        if scope == "direct":
            try:
                args.update(resolve_insights_contacts(rest, {"p_contact": filters["p_contact"]}))
            except UnverifiedContact as exc:
                return jsonify(error=str(exc)), 400
            except (ValueError, TypeError, KeyError):
                return jsonify(error="Contact lookup unavailable. Try again."), 503
        rpc = "mm_insights_direct_dashboard" if scope == "direct" else "mm_insights_dashboard"
        try:
            data=rest("rpc/"+rpc,"POST",args)
        except (ValueError,TypeError,KeyError) as exc:
            # No raw SQL errors or message bodies in client response or logs.
            code=re.search(r"Upstream request failed: (\d{3})",str(exc))
            current_app.logger.warning(
                "insights_rpc_failed upstream_http=%s",
                code.group(1) if code else "unknown"
            )
            migration = "insights_conversation_scope.sql" if scope == "direct" else "insights_schema.sql"
            return jsonify(error=f"Insights unavailable. Run {migration} in Supabase SQL Editor, then refresh."),503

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
                    "conversation_type":scope,
                    "start_date":request.json.get("start_date") or "",
                    "end_date":request.json.get("end_date") or "",
                    "timezone":filters["p_timezone"]
                }
            }
        except (TypeError,ValueError,KeyError,AttributeError):
            return jsonify(error="Invalid insights response; verify SQL function."),503
        return jsonify(**result)

    @app.post("/api/insights/advanced")
    def advanced_message_insights():
        if not allowed():
            return jsonify(error="Unauthorized"),401
        payload=request.get_json(silent=True)
        try:
            filters=parse_filters(payload)
            scope=conversation_scope(payload)
            def compare_name(field):
                name=payload.get(field,"")
                if not isinstance(name,str) or len(name)>100 or any(ord(ch)<32 for ch in name):
                    raise ValueError("Comparison contacts must be at most 100 characters")
                return name.strip()
            a=compare_name("compare_a")
            b=compare_name("compare_b")
            if bool(a) != bool(b):
                raise ValueError("Enter both comparison contacts, or leave both blank")
            if a and a.casefold()==b.casefold():
                raise ValueError("Choose two different contact filters")
        except (ValueError,OverflowError) as exc:
            return jsonify(error=str(exc)),400

        args=dict(filters,p_compare_a=a or None,p_compare_b=b or None)
        if scope == "direct":
            try:
                args.update(resolve_insights_contacts(rest, {
                    "p_contact": filters["p_contact"], "p_compare_a": a, "p_compare_b": b,
                }))
            except UnverifiedContact as exc:
                return jsonify(error=str(exc)), 400
            except (ValueError, TypeError, KeyError):
                return jsonify(error="Contact lookup unavailable. Try again."), 503
            if a and args["p_compare_a"] == args["p_compare_b"]:
                return jsonify(error="Choose two different contacts"), 400
        rpc = "mm_insights_direct_advanced" if scope == "direct" else "mm_insights_advanced"
        try:
            data=rest("rpc/"+rpc,"POST",args)
        except (ValueError,TypeError,KeyError) as exc:
            code=re.search(r"Upstream request failed: (\\d{3})",str(exc))
            current_app.logger.warning("advanced_insights_rpc_failed upstream_http=%s",
                code.group(1) if code else "unknown")
            migration = "insights_conversation_scope.sql" if scope == "direct" else "insights_advanced_schema.sql"
            return jsonify(error=f"Advanced insights unavailable. Run {migration} in Supabase SQL Editor, then refresh."),503

        def count(n):
            return max(0,int(n))
        def minutes(n):
            return None if n is None else max(0,round(float(n),1))
        try:
            if not isinstance(data,dict):
                raise TypeError("Expected aggregate JSON")
            response=data["response_times"]
            starts=data["conversation_starts"]
            hourly=data["hourly"]
            weekdays=data["weekdays"]
            chats=data["top_initiated_chats"]
            comparisons=data["comparisons"]
            if not (isinstance(hourly,list) and len(hourly)==24 and
                    isinstance(weekdays,list) and len(weekdays)==7 and
                    isinstance(chats,list) and isinstance(comparisons,list) and
                    isinstance(response,dict) and isinstance(starts,dict)):
                raise TypeError("Missing aggregate data")
            # Allowlist response so private rows cannot leak via an
            # unexpected Supabase function change.
            result={
                "method":"direction_switch_estimates_v1",
                "reply_window_hours":6,"conversation_gap_hours":12,
                "hourly":[{
                    "hour":int(row["hour"]),"total":count(row["total"])
                } for row in hourly],
                "weekdays":[{
                    "day":int(row["day"]),"total":count(row["total"])
                } for row in weekdays],
                "response_times":{
                    "my_samples":count(response["my_samples"]),
                    "their_samples":count(response["their_samples"]),
                    "my_avg_minutes":minutes(response["my_avg_minutes"]),
                    "their_avg_minutes":minutes(response["their_avg_minutes"]),
                    "my_median_minutes":minutes(response["my_median_minutes"]),
                    "their_median_minutes":minutes(response["their_median_minutes"])
                },
                "conversation_starts":{
                    "by_me":count(starts["by_me"]),
                    "by_others":count(starts["by_others"])
                },
                "top_initiated_chats":[{
                    "label":str(row["label"])[:160],
                    "by_me":count(row["by_me"]),
                    "by_others":count(row["by_others"]),
                    "total":count(row["total"])
                } for row in chats[:10]],
                "comparisons":[{
                    "slot":str(row["slot"])[:1],
                    "label":({"A": a, "B": b}.get(row["slot"], "") if scope == "direct"
                             else str(row["label"])[:100]),
                    "total":count(row["total"]),
                    "sent":count(row["sent"]),
                    "received":count(row["received"]),
                    "my_avg_minutes":minutes(row["my_avg_minutes"]),
                    "my_median_minutes":minutes(row["my_median_minutes"]),
                    "my_samples":count(row["my_samples"])
                } for row in comparisons[:2]],
                "filters":{
                    "contact":filters["p_contact"] or "",
                    "conversation_type":scope,
                    "start_date":payload.get("start_date") or "",
                    "end_date":payload.get("end_date") or "",
                    "timezone":filters["p_timezone"],
                    "compare_a":a,"compare_b":b
                }
            }
            if ([row["hour"] for row in result["hourly"]] != list(range(24))
                or [row["day"] for row in result["weekdays"]] != list(range(1,8))):
                raise ValueError("Unexpected activity buckets")
        except (TypeError,ValueError,KeyError,AttributeError,OverflowError):
            return jsonify(error="Invalid advanced insights response; verify SQL function."),503
        return jsonify(**result)
