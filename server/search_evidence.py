"""Search provenance and proof rules independent of model wording."""


class SearchScopeError(ValueError):
    """A public, non-sensitive tool correction the model can act on."""


class SearchCoverage:
    def __init__(self):
        self.searches = []
        self.pending = None
        self.recovery_used = False

    def record(self, kind, scope, target, start_date, end_date, direction,
               query, total, returned, *, offset=0, recover=False):
        self.searches.append(dict(kind=kind,scope=scope,target=target,
            start_date=start_date,end_date=end_date,direction=direction,
            query_present=bool(query.strip()),query_length=len(query),
            total_count=total,returned=returned,offset=offset))
        filters=dict(scope=scope,target=target,start_date=start_date,end_date=end_date,direction=direction)
        if (self.pending == filters and kind=='read' and not query.strip()
                and offset==0 and (returned>0 or total==0)):
            self.pending = None
        if (recover and query.strip() and returned==0 and scope in {'direct','author','group'}
                and start_date and end_date and not self.recovery_used):
            self.pending=dict(scope=scope,target=target,start_date=start_date,
                              end_date=end_date,direction=direction)

    def take_recovery(self):
        if self.pending is None or self.recovery_used:
            return None
        self.recovery_used = True
        return self.pending


def calculation_text(fact):
    """Render exact server results without promoting a lexical miss into absence."""
    if fact.get('kind') == 'activity':
        return fact['calculation']
    if fact.get('kind') not in {'population_count','query_count'}:
        return None
    text = f"Found {fact['total_count']} synced messages"
    if 'sent' in fact and 'received' in fact:
        text += f" ({fact['sent']} sent, {fact['received']} received)"
    if fact.get('subject'):
        text += ' ' + fact['subject']
    if fact.get('direction') in {'Sent','Received'}:
        text += ' in the ' + fact['direction'].lower() + ' direction'
    if fact['kind'] == 'query_count':
        text += ' matching the full-text query ' + repr(fact['query'])
    if fact.get('start_date'):
        text += ' from ' + fact['start_date']
    if fact.get('end_date'):
        text += ' through ' + fact['end_date']
    return text + '. This count applies to synchronized data only.'


def absence_proven(facts, request_dates=None, subjects=()):
    if not facts or any(f.get('kind')!='population_count' or f.get('total_count')!=0
                        or f.get('query') for f in facts):
        return False
    if request_dates is not None:
        window=request_dates.messages
        expected=(window.start.isoformat(),window.end.isoformat()) if window else (None,None)
        if any((f.get('start_date'),f.get('end_date'))!=expected for f in facts):
            return False
    if subjects:
        expected={(s['scope'],s['target'],s['direction']) for s in subjects}
        proven={(f.get('scope'),f.get('target'),f.get('direction')) for f in facts}
        if not expected <= proven:
            return False
    return True
