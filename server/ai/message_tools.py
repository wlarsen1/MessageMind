"""Validated read-only tools and request-local evidence for the message assistant."""
from datetime import date, datetime, time, timedelta, timezone
import json

from server.retrieval.chronological_router import canonical_sender
from server.contacts.contact_resolution import resolve, choice_prompt
from server.retrieval.direct_discussion_router import verified_direct_discussion_hits
from server.retrieval.hybrid_retrieval import query_candidates

from server.ai.message_tool_schema import validate_arguments
from server.planning.request_dates import RequestDates
from server.retrieval.search_evidence import SearchCoverage, SearchScopeError
from server.observability.search_trace import identity_lookup
from server.infrastructure.upstream_errors import UpstreamError


def sent_weekday(timestamp,tz):
    try:
        stamp=datetime.fromisoformat(str(timestamp).replace('Z','+00:00'))
        return stamp.astimezone(tz).strftime('%A') if stamp.tzinfo is not None else None
    except (ValueError,TypeError,OverflowError):
        return None


class MessageTools:
    """Only this object can translate model handles into database identities."""

    def __init__(self, rest, embedding_request, tz, selected_key=None, contact_filter="", request_dates=None):
        self.rest = rest
        self.embedding_request = embedding_request
        self.tz = tz
        self.request_dates = request_dates or RequestDates()
        self.selected_key = selected_key
        self.contact_filter = contact_filter
        self.contacts = {}
        self.groups = {}
        self.evidence = {}
        self.by_guid = {}
        self.choices = []
        self.unresolved = False
        self.clarification_prompt = None
        self.notices = []
        self.event_windows = ([self.request_dates.events.as_dict()]
                              if self.request_dates.events else [])
        for kind, window in self.request_dates.as_dict().items():
            if window:
                self.notices.append(f"Request {kind.replace('_', ' ')}: {window['start_date']} through {window['end_date']} ({tz}).")
        self.facts = []
        self.evidence_chars = 0
        self.query_cache = {}
        self.coverage = SearchCoverage()
        self.bound_subjects = []
        self.population_bound = False
        self.global_direction = 'either'
        self.hydrated_threads=set()
        self.metadata_cache={}
        self.overview_samples=[]
        self.event_context_refs={}
        self.daily_exclusions=set()
        from server.observability.search_trace import current_trace
        trace=current_trace()
        if trace:trace.tools=self

    def set_request_dates(self,dates):
        self.request_dates=dates
        from server.observability.search_trace import current_trace
        trace=current_trace()
        if trace:trace.dates_ready=True
        self.event_windows=[dates.events.as_dict()] if dates.events else []
        self.notices=[f"Request {kind.replace('_',' ')}: {window['start_date']} through {window['end_date']} ({self.tz})."
                      for kind,window in dates.as_dict().items() if window]

    def resolve_reference(self,kind,phrase):
        if kind=='person':
            result=self.find_contact(phrase)
            if not result['resolved']:
                self.clarification_prompt=result['notice']
                return None
            return dict(target=result['target'],name=result['name'])
        result=self.find_group(phrase)
        exact=[g for g in result['groups'] if g['name'].casefold()==phrase.casefold()]
        candidates=exact or result['groups']
        if result['ambiguous'] or len(candidates)!=1:
            self.clarification_prompt=self.clarification_prompt or 'Which saved group do you mean?'
            return None
        return dict(target=candidates[0]['target'],name=candidates[0]['name'])

    def bind_prepared_subjects(self,subjects,targets,global_direction='either'):
        if len(subjects)!=len(targets) or len(set(targets))!=len(targets):
            raise SearchScopeError('Invalid resolved subject handles')
        bindings=[]
        for subject,target in zip(subjects,targets):
            store=self.groups if subject.scope=='group' else self.contacts
            if target not in store:
                raise SearchScopeError('Subject was not resolved from metadata')
            bindings.append(dict(scope=subject.scope,target=target,direction=subject.direction))
        self.bound_subjects=bindings
        self.population_bound=True
        self.global_direction=global_direction
        if not bindings:
            self.notices.append('All conversations; '+{'either':'both message directions','Received':'received messages','Sent':'sent messages'}[global_direction]+'.')
        for subject in self.planned_subjects():
            scope={'author':'Messages written by','direct':'One-to-one messages with','group':'Messages in group'}[subject['scope']]
            suffix=' (including group chats)' if subject['scope']=='author' else ''
            self.notices.append(f"{scope} {subject['name']}{suffix}.")

    def execute(self, name, arguments):
        from server.observability.search_trace import current_trace
        trace=current_trace()
        before=len(self.evidence)
        try:
            result=self._execute(name,arguments)
        except UpstreamError:
            if trace:trace.record(name,'failed')
            raise
        except SearchScopeError:
            if trace:trace.record(name,'scope_rejected')
            raise
        except (ValueError,TypeError,KeyError):
            if trace:trace.record(name,'invalid_result')
            raise
        else:
            if trace:trace.record(name,'complete',new_evidence=len(self.evidence)-before)
            return result

    def _execute(self, name, arguments):
        validate_arguments(name, arguments)
        arguments = self._planned_arguments(name,arguments)
        method = getattr(self, name)
        cache_key = json.dumps([name, arguments], sort_keys=True)
        if cache_key not in self.query_cache:
            result=method(**arguments)
            if name in {'read_messages','search_topic'} and arguments.get('query','').strip():
                from server.retrieval.evidence_windows import attach_context
                result=attach_context(self,result)
            self.query_cache[cache_key] = result
        return self.query_cache[cache_key]

    def bind_subjects(self, subjects):
        targets=[]
        for subject in subjects:
            reference=self.resolve_reference('group' if subject.scope=='group' else 'person',subject.phrase)
            if reference is None:
                return False
            targets.append(reference['target'])
        self.bind_prepared_subjects(subjects,targets)
        return True

    def _metadata_rest(self,path,method='GET',data=None):
        key=json.dumps([path,method,data],sort_keys=True)
        if key not in self.metadata_cache:
            self.metadata_cache[key]=self.rest(path,method,data)
        return self.metadata_cache[key]

    def planned_subjects(self):
        return [{**binding,"name":(self.groups if binding["scope"]=="group" else self.contacts)
                 [binding["target"]]["name"]} for binding in self.bound_subjects]

    def _planned_arguments(self,name,arguments):
        if self.daily_exclusions and name in {'read_messages','count_messages','message_activity','search_event_plans'}:
            raise SearchScopeError('Use the supplied daily coverage; this aggregate cannot exclude previously summarized conversations')
        if self.population_bound and not self.bound_subjects and name in {
                'read_messages','search_topic','count_messages','search_event_plans','message_activity'}:
            if name=='message_activity':
                if arguments['kind'] in {'presence','message_count'}:
                    raise SearchScopeError('Use read_messages or count_messages for the global population')
                return {**arguments,'target':'','direction':{'either':'total','Received':'received','Sent':'sent'}[self.global_direction]}
            result={**arguments,'scope':'all','target':''}
            if 'direction' in result:
                result['direction']=self.global_direction
            return result
        if not self.bound_subjects or name not in {
                "read_messages","search_topic","count_messages","search_event_plans","message_activity"}:
            return arguments
        binding=next((b for b in self.bound_subjects if b["target"]==arguments.get("target")),None)
        if binding is None and len(self.bound_subjects)==1 and not arguments.get("target"):
            binding=self.bound_subjects[0]
        if binding is None:
            raise SearchScopeError("Use one of the research plan's resolved targets")
        if name=="message_activity":
            if binding["scope"]!="direct" or arguments["kind"] not in {"presence","message_count"}:
                raise SearchScopeError("Use read_messages or count_messages for this planned scope")
            direction={"either":"total","Sent":"sent","Received":"received"}[binding["direction"]]
            return {**arguments,"target":binding["target"],"direction":direction}
        result={**arguments,"scope":binding["scope"],"target":binding["target"]}
        if "direction" in result:
            result["direction"]=binding["direction"]
        return result

    @identity_lookup('person')
    def find_contact(self, name):
        if self.population_bound and not self.bound_subjects:
            raise SearchScopeError('This request searches all conversations; names are not population selectors')
        resolved, choices = resolve(self._metadata_rest, name, self.selected_key)
        if self.bound_subjects:
            allowed={self.contacts[b["target"]]["address"] for b in self.bound_subjects if b["scope"]!="group"}
            if not resolved or (allowed and resolved["address"] not in allowed):
                raise SearchScopeError("Use the research plan's already resolved subjects")
        self.choices = choices
        self.unresolved = not bool(resolved)
        self.clarification_prompt = (f"I couldn't match '{name}' to a synced contact. What is their saved name or number?"
                                     if not resolved else None)
        if not resolved:
            return {"resolved": False, "choices": choices,
                    "notice": choice_prompt(name, choices) if choices else
                    self.clarification_prompt}
        if self.contact_filter:
            fixed, alternatives = resolve(self._metadata_rest, self.contact_filter, self.selected_key)
            if not fixed or alternatives or fixed["address"] != resolved["address"]:
                raise ValueError("Contact conflicts with the owner's explicit filter")
        if not resolved["address"]:
            raise ValueError("This contact does not have a verified address")
        handle = next((key for key, value in self.contacts.items()
                       if value["address"] == resolved["address"]), None)
        handle = handle or "C" + str(len(self.contacts) + 1)
        self.contacts[handle] = resolved
        return {"resolved": True, "target": handle, "name": resolved["name"],
                "notice": "direct means exchanged one-to-one texts; author means their received texts in direct and group chats."}

    @identity_lookup('group')
    def find_group(self, name):
        if self.population_bound and not self.bound_subjects:
            raise SearchScopeError('Use retrieved stable-thread context within the global population')
        if self.bound_subjects:
            matches=[b for b in self.bound_subjects if b["scope"]=="group"
                     and name.casefold() in self.groups[b["target"]]["name"].casefold()]
            if not matches:
                raise SearchScopeError("Use the planned targets; read_thread supplies same-thread context")
            return {"groups":[dict(target=b["target"],name=self.groups[b["target"]]["name"],
                                   stable_identity=bool(self.groups[b["target"]].get("chat_guid"))) for b in matches],
                    "ambiguous":len(matches)>1}
        result = self._metadata_rest("rpc/mm_tool_groups", "POST", {"p_name": name})
        if not isinstance(result, dict) or not isinstance(result.get("groups"), list):
            raise TypeError("Invalid group directory response")
        rows = result["groups"]
        # A partially replayed group has both old label-only rows and new ID
        # rows. Offer the qualified stored-label population when exactly one
        # stable thread is known. Multiple stable threads stay ambiguous.
        exact = [row for row in rows if str(row.get("name", "")).casefold() == name.casefold()]
        stable = [row for row in exact if row.get("chat_guid")]
        if (len(stable) == 1 and len(exact) > 1 and len(exact) == len(rows)
                and result.get("truncated") is not True):
            rows = [dict(name=name, chat_guid=None,
                         first_at=min(row["first_at"] for row in exact),
                         last_at=max(row["last_at"] for row in exact),
                         message_count=sum(row["message_count"] for row in exact))]
        self.unresolved = not bool(rows)
        output = []
        exact_names = [row for row in rows if str(row.get("name", "")).casefold() == name.casefold()]
        names = [str(row.get("name", "")).casefold() for row in rows]
        ambiguous = len(exact_names) > 1 or result.get("truncated") is True
        self.clarification_prompt = ("I found multiple group threads with that name. Which group do you mean?"
                                     if ambiguous else ("I couldn’t resolve that group. Which saved group do you mean?"
                                                        if not rows else None))
        for row in rows[:20]:
            handle = "G" + str(len(self.groups) + 1)
            self.groups[handle] = dict(row, ambiguous=ambiguous or names.count(str(row["name"]).casefold())>1)
            output.append({"target": handle, "name": row["name"], "first_date": row["first_at"],
                           "last_date": row["last_at"], "message_count": row["message_count"],
                           "stable_identity": bool(row.get("chat_guid"))})
        return {"groups": output, "ambiguous": ambiguous,
                "notice": "Ask the owner to distinguish same-named threads before reading."
                if ambiguous else "Legacy records without chat IDs identify a stored group label only."}

    def _filters(self, scope, target, start_date, end_date, direction):
        if self.population_bound and not self.bound_subjects:
            if scope!='all' or target:
                raise SearchScopeError('Search conflicts with the global population')
            direction=self.global_direction
        if self.bound_subjects:
            binding=next((b for b in self.bound_subjects if b["target"]==target),None)
            if binding is None or scope!=binding["scope"]:
                raise SearchScopeError("Search scope conflicts with the validated research plan")
            direction=binding["direction"]
        if self.unresolved:
            raise ValueError("Resolve the requested person or group before retrieving messages")
        if scope == "author" and direction == "Sent":
            raise SearchScopeError("Author scope reads the contact’s received messages. Use Received/either, or use direct for your sent texts.")
        params = {"p_scope": scope, "p_direction": direction}
        if scope in {"direct", "author"}:
            contact = self.contacts.get(target)
            if contact is None:
                raise ValueError("Resolve a contact before using this scope")
            params["p_identity"] = contact["address"]
        elif scope == "group":
            group = self.groups.get(target)
            if group is None or group["ambiguous"]:
                raise ValueError("Resolve one unambiguous group before reading")
            params["p_chat_guid"] = group.get("chat_guid")
            params["p_group_label"] = None if group.get("chat_guid") else group["name"]
            if not group.get("chat_guid"):
                notice = "Some group records lack stable chat IDs. Separate older threads with this name cannot be distinguished."
                if notice not in self.notices:
                    self.notices.append(notice)
        elif target:
            raise ValueError("Global scope does not accept a target")
        if self.contact_filter and scope not in {"direct", "author"}:
            raise ValueError("This request has an explicit contact filter")
        for field, value in (("p_start", start_date), ("p_end", end_date)):
            if value:
                day = date.fromisoformat(value)
                if day.isoformat() != value:
                    raise ValueError("Use a YYYY-MM-DD calendar date")
                if field == "p_end":
                    day += timedelta(days=1)
                params[field] = datetime.combine(day, time.min, tzinfo=self.tz).astimezone(timezone.utc).isoformat()
        if params.get("p_start") and params.get("p_end") and params["p_start"] >= params["p_end"]:
            raise ValueError("Date range ends before it starts")
        return self.request_dates.constrain_messages(params, self.tz)

    def _remember(self, rows, *, context=False):
        from server.ai.evidence import local_stamp
        output = []
        for row in rows:
            if self.daily_exclusions:
                from server.retrieval.daily_conversations import conversation_key
                if conversation_key(row) in self.daily_exclusions:
                    continue
            if not self.request_dates.contains_message(row.get("timestamp"), self.tz):
                continue
            guid = row.get("guid")
            if not isinstance(guid, str) or not guid:
                raise ValueError("Message has no verified ID")
            ref = self.by_guid.get(guid)
            if ref is None:
                record = {key: row.get(key) for key in (
                    "guid", "timestamp", "direction", "sender", "contact_name", "conversation", "chat_guid", "chat_kind")}
                record.update(context_only=context,body=str(row.get("body") or "")[:900],
                              link_preview_title=str(row.get("link_preview_title") or "")[:500])
                size = len(json.dumps(record))
                if len(self.evidence) >= 36 or self.evidence_chars + size > 32000:
                    break
                ref = "M" + str(len(self.evidence) + 1)
                record.update(
                    ref=ref, local_time=local_stamp(row.get("timestamp"), self.tz),
                    sent_weekday=sent_weekday(row.get('timestamp'),self.tz),
                    speaker="you" if row.get("direction") == "Sent" else (
                        row.get("contact_name") or row.get("sender") or "unknown sender"),
                )
                self.evidence[ref] = record
                self.by_guid[guid] = ref
                self.evidence_chars += size
            record = self.evidence[ref]
            if not context:
                record["context_only"] = False
            if row.get("chat_guid") and not record.get("chat_guid"):
                record["chat_guid"] = row["chat_guid"]
            preview = str(row.get("link_preview_title") or "")[:500]
            if preview and not record.get("link_preview_title") and self.evidence_chars+len(preview)<=32000:
                record["link_preview_title"] = preview
                self.evidence_chars += len(preview)
            output.append({key: value for key, value in record.items()
                           if key not in {"guid", "chat_guid", "chat_kind"}})
        return output

    def _query(self, params):
        data = self.rest("rpc/mm_tool_messages", "POST", params)
        if (not isinstance(data, dict) or not isinstance(data.get("messages"), list)
                or type(data.get("total_count")) is not int or data["total_count"] < 0):
            raise TypeError("Invalid message population response")
        for row in data["messages"]:
            if not self.request_dates.contains_message(row.get("timestamp"), self.tz):
                raise ValueError("Database result is outside the request date scope")
            if params["p_scope"] == "direct" and (
                    row.get("verified_identity") != params["p_identity"] or row.get("chat_kind") != "direct"):
                raise ValueError("Message is outside the verified direct conversation")
            if params["p_scope"] == "author" and (
                    row.get("direction") != "Received" or canonical_sender(row.get("sender")) != params["p_identity"]):
                raise ValueError("Message is outside the verified author scope")
            if params.get("p_chat_guid") and row.get("chat_guid") != params["p_chat_guid"]:
                raise ValueError("Message is from a different group thread")
        return data

    def _effective_dates(self, params):
        start = (datetime.fromisoformat(params["p_start"]).astimezone(self.tz).date().isoformat()
                 if params.get("p_start") else None)
        end = ((datetime.fromisoformat(params["p_end"]).astimezone(self.tz).date()
                - timedelta(days=1)).isoformat() if params.get("p_end") else None)
        return start, end

    def _fact_scope(self, scope, target, query):
        if scope in {"direct","author"}:
            subject = ("with " if scope=="direct" else "from ") + self.contacts[target]["name"]
        elif scope=="group":
            subject = "in " + str(self.groups[target]["name"])
        else:
            subject = "across all conversations"
        return dict(kind="query_count" if query.strip() else "population_count",subject=subject)

    def recover_empty_search(self):
        filters = self.coverage.take_recovery()
        if filters is None:
            return None
        result = self.read_messages(**filters,query="",order="newest",limit=12,offset=0)
        return {"population_context":result,
                "notice":"Recovery removed keywords only, preserving the original identity, dates and direction. "
                         "These are population-context messages, not verified matches for the original query. "
                         "Inspect their content before answering; an empty relevance search does not establish absence."}

    def read_messages(self, scope, target, start_date, end_date, direction, query, order, limit, offset):
        params = self._filters(scope, target, start_date, end_date, direction)
        direction = params["p_direction"]
        params.update(p_query=query, p_order=order, p_limit=limit, p_offset=offset)
        data = self._query(params)
        start_date, end_date = self._effective_dates(params)
        records = self._remember(data["messages"])
        self.coverage.record("read",scope,target,start_date,end_date,direction,query,
                             data["total_count"],len(records),offset=offset,recover=True)
        fact = {**self._fact_scope(scope,target,query), "scope": scope, "target": target, "start_date": start_date, "end_date": end_date,
                "direction": direction, "query": query, "total_count": data["total_count"],
                "order": order, "offset": offset, "shown": len(records)}
        fact["fact_id"] = "F" + str(len(self.facts) + 1)
        self.facts.append(fact)
        return {**fact, "messages": records,
                "has_more": offset + len(records) < data["total_count"],
                "notice": "This page is a subset of the counted synced population."}

    def count_messages(self, scope, target, start_date, end_date, direction, query):
        params = self._filters(scope, target, start_date, end_date, direction)
        direction = params["p_direction"]
        params.update(p_query=query, p_limit=0)
        data = self._query(params)
        start_date, end_date = self._effective_dates(params)
        if (type(data.get("sent")) is not int or type(data.get("received")) is not int
                or data["sent"] + data["received"] != data["total_count"]):
            raise ValueError("Inconsistent population counts")
        self.coverage.record("count",scope,target,start_date,end_date,direction,query,data["total_count"],0)
        fact = dict(**self._fact_scope(scope,target,query),scope=scope, target=target, start_date=start_date, end_date=end_date,
                    direction=direction, query=query, total_count=data["total_count"],
                    sent=data["sent"], received=data["received"])
        fact["fact_id"] = "F" + str(len(self.facts) + 1)
        self.facts.append(fact)
        return fact

    def search_topic(self, scope, target, start_date, end_date, direction, query):
        params = self._filters(scope, target, start_date, end_date, direction)
        direction = params["p_direction"]
        # Exact lexical retrieval also covers unembedded messages and synced link titles.
        params.update(p_query=query, p_order="relevance", p_limit=12)
        population = self._query(params)
        lexical = population["messages"]
        semantic = []
        if scope in {"all", "direct"}:
            vectors, _ = self.embedding_request([query])
            period = {"query_from": params.get("p_start"), "query_to": params.get("p_end")}
            if scope == "direct":
                semantic, _ = verified_direct_discussion_hits(
                    self.rest, vectors[0], {"topic": query}, self.contacts[target], period)
            else:
                semantic, _, _ = query_candidates(self.rest, vectors[0], query, "", period)
            semantic = [row for row in semantic if direction == "either" or row.get("direction") == direction]
        records = self._remember(lexical + semantic)
        start_date,end_date = self._effective_dates(params)
        self.coverage.record("topic",scope,target,start_date,end_date,direction,query,
                             population["total_count"],len(records),recover=True)
        return {"messages": list({row["ref"]: row for row in records}.values()),
                "complete": False, "notice": "Relevance sample. Never use this result to claim no messages exist or to calculate an exact first, last or count."}

    def search_event_plans(self, scope, target, event_start_date, event_end_date, query):
        # Event dates and message dates are separate inputs. Interpret the event
        # through a lead-up window instead of filtering messages to its day.
        event_start, event_end = self.request_dates.constrain_events(
            date.fromisoformat(event_start_date), date.fromisoformat(event_end_date))
        event_start_date, event_end_date = event_start.isoformat(), event_end.isoformat()
        today = datetime.now(timezone.utc).astimezone(self.tz).date()
        search_start = min(today, event_start) - timedelta(days=21)
        search_end = min(today, event_end)
        topic = query or ("arrangements appointments and activities scheduled for "
                          + event_start.strftime("%A %B %d %Y"))
        relevant = []
        if query or scope in {"all", "direct"}:
            relevant = self.search_topic(scope, target, search_start.isoformat(),
                                         search_end.isoformat(), "either", topic)["messages"]
        recent = self.read_messages(scope, target, search_start.isoformat(),
                                    search_end.isoformat(), "either", "", "newest", 6, 0)
        records = {record["ref"]: record for record in relevant + recent["messages"]}
        notice = (f"Searched messages sent from {search_start.isoformat()} through "
                  f"{search_end.isoformat()} for arrangements on {event_start_date}"
                  + (f" through {event_end_date}" if event_end != event_start else "") + ".")
        if notice not in self.notices:
            self.notices.append(notice)
        self.event_windows.append({"start_date": event_start_date, "end_date": event_end_date})
        from server.retrieval.evidence_windows import attach_context
        return attach_context(self,{"event_start_date": event_start_date, "event_end_date": event_end_date,
                "event_start_weekday":event_start.strftime('%A'),"event_end_weekday":event_end.strftime('%A'),
                "message_start_date": search_start.isoformat(), "message_end_date": search_end.isoformat(),
                "messages": list(records.values()), "complete": False,
                "notice": "Verify each event date from message content and same-thread context. "
                          "Resolve tomorrow and weekdays relative to that message's local timestamp. "
                          "An old plan for a different date is insufficient. Check nearby context "
                          "for acceptance, changes or cancellation."},max_threads=4,page_size=4,event=True)

    def message_activity(self, kind, target, start_date, end_date, direction):
        from server.retrieval.activity_router import activity_answer
        from server.contacts.contact_resolution import as_target
        named = kind in {"presence", "message_count"}
        params = self._filters("direct" if named else "all", target, start_date, end_date, "either")
        contact = as_target(params["p_identity"]) if named else None
        start_date, end_date = self._effective_dates(params)
        period = start_date if start_date == end_date else start_date + " through " + end_date
        result = activity_answer(self.rest, "", contact, self.tz,
                                 {"kind": kind, "direction": direction},
                                 date_range=(params["p_start"], params["p_end"], period))
        records = self._remember(result["sources"])
        fact = {"kind":"activity", "fact_id": "F" + str(len(self.facts) + 1),
                "calculation": result["answer"], "start_date": start_date,
                "end_date": end_date, "activity": result.get("activity")}
        self.facts.append(fact)
        return {**fact, "messages": records}

    def read_thread(self, source_id, mode, cursor_source_id, page_size):
        if source_id not in self.evidence or (
                cursor_source_id is not None and cursor_source_id not in self.evidence):
            raise ValueError("Only retrieved source IDs can be used for thread pages")
        anchor = self.evidence[source_id]
        cursor = self.evidence[cursor_source_id] if cursor_source_id else None
        data = self.rest("rpc/mm_thread_context", "POST", {
            "p_anchor_guid": anchor["guid"], "p_mode": mode,
            "p_cursor_guid": cursor["guid"] if cursor else None, "p_page_size": page_size,
        })
        if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
            raise TypeError("Invalid thread context response")
        rows = data["messages"]
        threads = {row.get("chat_guid") for row in rows}
        if rows and (None in threads or len(threads)!=1
                     or (anchor.get("chat_guid") and threads!={anchor["chat_guid"]})):
            raise ValueError("Thread page contains mixed or unverified chat IDs")
        scoped_rows = [row for row in rows
                       if self.request_dates.contains_message(row.get("timestamp"), self.tz)]
        records = self._remember(scoped_rows,context=True)
        return {"available": data.get("available") is True, "messages": records,
                "evidence_limit_reached": len(records) < len(scoped_rows),
                "outside_request_dates_excluded": len(rows) - len(scoped_rows),
                "has_older": data.get("has_older") is True, "has_newer": data.get("has_newer") is True,
                "notice": "Read other pages when an agreement spans several messages. "
                          "Missing stable chat IDs require the Mac metadata backfill."}

    def open_context(self, source_ids):
        pages = [self.read_thread(ref, "around", None, 6) for ref in source_ids]
        records = {row["ref"]: row for page in pages for row in page["messages"]}
        return {"messages": list(records.values()), "available": all(page["available"] for page in pages),
                "notice": "Context stays within each verified stable thread and can span hours or days. "
                          "Use read_thread to page further. Attribute each message to its explicit speaker."}

    def restore_history_sources(self, history):
        # Client-supplied answer text and source IDs are never trusted as evidence.
        guids = list(dict.fromkeys(guid for turn in history for guid in turn["source_guids"]))[-6:]
        if not guids or self.contact_filter:
            return []
        if self.bound_subjects or self.population_bound:
            from server.retrieval.history_evidence import restore_scoped_sources
            return restore_scoped_sources(self, guids)
        rows = self.rest("rpc/mm_answer_context", "POST", {"p_guids": guids, "p_radius": 0})
        if not isinstance(rows, list) or any(row.get("guid") not in guids for row in rows):
            raise ValueError("Invalid prior source response")
        return self._remember(rows)
