"""Read-only adapter to the real retrieval SQL in a disposable synthetic database."""
import json
import os
import re
import subprocess
from urllib.parse import parse_qs

RPCS = {'mm_tool_messages', 'mm_tool_groups', 'mm_thread_context'}


def literal(value):
    if value is None:
        return 'null'
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return "E'" + value.replace('\\', '\\\\').replace("'", "''") + "'"
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return 'array[' + ','.join(literal(v) for v in value) + ']::text[]'
    raise ValueError('Unsupported evaluation SQL argument')


class FixtureBackend:
    def __init__(self, database):
        self.database = database
        if self.query("select coalesce(jsonb_agg(version),'[]') from public.mm_evaluation_fixture") != ['synthetic-v1']:
            raise ValueError('Use the dedicated synthetic-v1 evaluation fixture')

    def query(self, sql):
        try:
            result = subprocess.run(['psql', '-d', self.database, '-X', '-A', '-t', '-q', '-v', 'ON_ERROR_STOP=1'],
                input='begin read only; set local statement_timeout=5000;\n' + sql + ';\nrollback;',
                capture_output=True, text=True, env=os.environ, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            # Connection strings may contain credentials; never print command args.
            raise RuntimeError('Evaluation database request could not complete') from None
        if result.returncode:
            raise RuntimeError('Evaluation SQL failed; verify the disposable database setup')
        return json.loads(result.stdout)

    def messages(self):
        return self.query("select coalesce(jsonb_agg(to_jsonb(m)),'[]') from public.messages m")

    def rest(self, path, method='POST', data=None):
        data = data or {}
        if path.startswith('messages?') and method == 'GET':
            filters = parse_qs(path.split('?',1)[1])
            if (set(filters) != {'select','guid','limit'} or filters['select'] != ['guid,timestamp']
                    or not filters['guid'][0].startswith('in.(') or not filters['guid'][0].endswith(')')):
                raise ValueError('Unsupported evaluation metadata query')
            guids = json.loads('[' + filters['guid'][0][4:-1] + ']')
            if not 1 <= len(guids) <= 6 or filters['limit'] != [str(len(guids))]:
                raise ValueError('Invalid evaluation citation hints')
            return self.query("select coalesce(jsonb_agg(jsonb_build_object('guid',guid,'timestamp',timestamp)),'[]') "
                              'from public.messages where guid=any(' + literal(guids) + ')')
        if method != 'POST':
            raise ValueError('Evaluation backend supports read-only RPCs only')
        if path == 'rpc/mm_contact_directory':
            return self.query("""
              with contacts as (
                select public.mm_tool_address(sender) as key,
                       public.mm_tool_address(sender) as address,
                       array_agg(distinct contact_name) filter(where contact_name is not null) as names,
                       array_agg(distinct conversation) as labels,max(timestamp) as latest
                from public.messages where chat_kind='direct' and direction='Received' and sender is not null
                group by public.mm_tool_address(sender)
              ) select jsonb_build_object('contacts',coalesce(jsonb_agg(to_jsonb(c)),'[]'),
                         'identity_count',count(*)) from contacts c where key is not null
            """)
        if path == 'rpc/mm_answer_context':
            return self.query('select coalesce(jsonb_agg(to_jsonb(m)),\'[]\') '
                              'from public.messages m where guid=any(' + literal(data['p_guids']) + ')')
        if path in {'rpc/mm_hybrid_answer_search', 'rpc/mm_answer_search','rpc/mm_direct_discussion_search'}:
            # This suite exercises lexical + chronological retrieval through real
            # PostgreSQL. It intentionally does not assess embedding quality.
            return []
        name = path.removeprefix('rpc/')
        if name not in RPCS or any(not re.fullmatch(r'p_[a-z_]+', key) for key in data):
            raise ValueError('Unsupported evaluation RPC')
        arguments = ','.join(key + '=>' + literal(value) for key, value in data.items())
        return self.query('select public.' + name + '(' + arguments + ')')
