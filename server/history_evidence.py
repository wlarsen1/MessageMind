"""Revalidate client-supplied citation hints through the current scoped reader."""
from datetime import datetime, timedelta
from urllib.parse import urlencode


def restore_scoped_sources(tools, guids):
    # Metadata locates the hint; it is not message evidence or proof of identity.
    quoted = ['"' + guid.replace('\\', '\\\\').replace('"', '\\"') + '"' for guid in guids]
    metadata = tools.rest('messages?' + urlencode({
        'select': 'guid,timestamp', 'guid': 'in.(' + ','.join(quoted) + ')',
        'limit': len(guids),
    }), 'GET')
    if not isinstance(metadata, list) or any(row.get('guid') not in guids for row in metadata):
        raise ValueError('Invalid prior citation metadata')
    anchors = []
    for hint in metadata:
        if not tools.request_dates.contains_message(hint.get('timestamp'), tools.tz):
            continue
        instant = datetime.fromisoformat(str(hint['timestamp']).replace('Z', '+00:00'))
        if instant.tzinfo is None:
            raise ValueError('Prior citation timestamp has no timezone')
        bindings=tools.bound_subjects or ([dict(scope='all',target='',direction=tools.global_direction)]
                                         if tools.population_bound else [])
        for binding in bindings:
            params = tools._filters(binding['scope'], binding['target'], None, None, binding['direction'])
            params.update(p_start=instant.isoformat(), p_end=(instant + timedelta(microseconds=1)).isoformat(),
                          p_query='', p_order='oldest', p_limit=12, p_offset=0)
            params = tools.request_dates.constrain_messages(params, tools.tz)
            # The existing SQL scope verifies author/direct identity and group ID.
            data = tools._query(params)
            matches = [row for row in data['messages'] if row['guid'] == hint['guid']]
            if matches:
                anchors.extend(tools._remember(matches))
                break
    if not anchors:
        return []
    # Neighbors are context only, not additional statements by the planned author.
    context = tools.open_context([row['ref'] for row in anchors])
    records = {row['ref']: row for row in [*anchors, *context['messages']]}
    return list(records.values())
