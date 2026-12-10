"""Synthetic background cache and resumable metadata regressions."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from mac import contact_cache, thread_metadata, auto_sync
from server.api import cloud_server


class BackgroundMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_invalid_snapshot_preserves_last_good_names(self):
        cache = self.base / 'contacts.json'
        contact_cache.save_contacts({'us:5550000001': 'Kate'}, cache)
        with self.assertRaises(ValueError):
            contact_cache.save_contacts({}, cache)
        self.assertEqual(contact_cache.read_contacts(cache), {'us:5550000001': 'Kate'})
        self.assertEqual(cache.stat().st_mode & 0o777, 0o600)

    def test_historical_metadata_resumes_without_bodies_or_message_checkpoint(self):
        db = self.base / 'chat.db'
        state = self.base / 'state.json'
        with sqlite3.connect(db) as conn:
            conn.executescript('''
              create table message (ROWID integer primary key, guid text, text text);
              create table chat (ROWID integer primary key, guid text, style integer);
              create table handle (ROWID integer primary key, id text);
              create table chat_message_join (chat_id integer, message_id integer);
              create table chat_handle_join (chat_id integer, handle_id integer);
              insert into chat values (1,'kate-thread',45),(2,'same-label-other-thread',43);
              insert into handle values (1,'+15550000001'),(2,'+15550000002');
              insert into chat_handle_join values (1,1),(2,1),(2,2);
              insert into message values (1,'old','private text'),(2,'ambiguous','private text'),(3,'new','private text');
              insert into chat_message_join values (1,1),(1,2),(2,2),(1,3);
            ''')
        sent = []
        def send(url, key, items):
            sent.extend(items)
        with patch.dict(os.environ, {'MESSAGEMIND_SYNC_KEY': 'x'*40}), patch.object(thread_metadata, 'send', side_effect=send):
            first = thread_metadata.refresh(2, True, {'us:5550000001':'Kate'}, db, state)
            self.assertFalse(first['complete'])
            self.assertEqual(json.loads(state.read_text())['before_id'], 2)
            thread_metadata.refresh(2, True, {'us:5550000001':'Kate'}, db, state)
        self.assertEqual([r['guid'] for r in sent], ['new', 'old'])
        self.assertTrue(all(r['chat_guid']=='kate-thread' for r in sent))
        self.assertEqual(set(sent[0]), {'guid','chat_guid','chat_kind','contact_name'})
        self.assertTrue(json.loads(state.read_text())['complete'])

    def test_upload_failure_does_not_advance_historical_cursor(self):
        db = self.base / 'chat.db'
        state = self.base / 'state.json'
        with sqlite3.connect(db) as conn:
            conn.executescript('''
              create table message (ROWID integer primary key, guid text);
              create table chat (ROWID integer primary key, guid text, style integer);
              create table handle (ROWID integer primary key, id text);
              create table chat_message_join (chat_id integer, message_id integer);
              create table chat_handle_join (chat_id integer, handle_id integer);
              insert into chat values (1,'thread',45);
              insert into message values (1,'message');
              insert into chat_message_join values (1,1);
            ''')
        with patch.dict(os.environ, {'MESSAGEMIND_SYNC_KEY':'x'*40}), patch.object(thread_metadata, 'send', side_effect=RuntimeError('no ack')):
            with self.assertRaises(RuntimeError):
                thread_metadata.refresh(2, True, None, db, state)
        self.assertFalse(state.exists())

    def test_no_new_messages_still_runs_both_metadata_tasks(self):
        from mac import sync_mac
        from subprocess import CompletedProcess
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            return CompletedProcess(command, 0, 'x'*40 if 'security' in command[0] else '', '')
        with patch.object(auto_sync, 'LOCK', self.base/'sync.lock'), patch.object(sync_mac, 'load_contacts', return_value={'us:5550000001':'Kate'}), patch.object(contact_cache, 'save_contacts'), patch.object(auto_sync.subprocess, 'run', side_effect=run):
            auto_sync.main()
        self.assertEqual([Path(c[1]).name for c in calls[1:]], ['sync_runner.py','live_contact_refresh.py','thread_metadata.py'])
        self.assertTrue(all('--contacts-cache' in c for c in calls[1:]))

    def test_stale_fallback_never_reverts_cloud_names(self):
        from mac import sync_mac
        from subprocess import CompletedProcess
        cache = self.base/'contacts.json'
        contact_cache.save_contacts({'us:5550000001':'Old Name'}, cache)
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            return CompletedProcess(command, 0, 'x'*40 if 'security' in command[0] else '', '')
        with patch.object(auto_sync, 'LOCK', self.base/'sync.lock'), patch.object(contact_cache, 'CACHE', cache), patch.object(sync_mac, 'load_contacts', side_effect=RuntimeError('permission denied')), patch.object(auto_sync.subprocess, 'run', side_effect=run):
            auto_sync.main()
        self.assertEqual([Path(c[1]).name for c in calls[1:]], ['sync_runner.py','thread_metadata.py'])
        self.assertNotIn('--contacts-cache', calls[-1])

    def test_metadata_endpoint_is_authenticated_and_strips_message_text(self):
        with patch.object(cloud_server, 'SYNC', 'x'*40), patch.object(cloud_server, 'rest', return_value=1) as rest:
            client = cloud_server.app.test_client()
            item = dict(guid='m', chat_guid='thread', chat_kind='direct', contact_name='Kate', body='private text')
            self.assertEqual(client.post('/api/sync/thread-metadata', json=[item]).status_code, 401)
            result = client.post('/api/sync/thread-metadata', json=[item], headers={'X-Sync-Key':'x'*40})
            self.assertEqual(result.status_code, 200)
            self.assertNotIn('body', rest.call_args.args[2]['p_items'][0])
            item['chat_kind'] = 'group'
            self.assertEqual(client.post('/api/sync/thread-metadata', json=[item], headers={'X-Sync-Key':'x'*40}).status_code, 400)



if __name__ == '__main__':
    unittest.main()
