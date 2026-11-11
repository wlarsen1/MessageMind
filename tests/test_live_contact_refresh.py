"""Offline regression tests; synthetic contacts, never real user data."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mac import live_contact_refresh as refresh


class LiveContactRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.db=self.base/"chat.db"
        conn=sqlite3.connect(self.db)
        conn.executescript("""
            create table chat (ROWID integer primary key, style integer);
            create table handle (ROWID integer primary key, id text);
            create table chat_handle_join (chat_id integer, handle_id integer);
            create table message (ROWID integer primary key, guid text);
            create table chat_message_join (chat_id integer, message_id integer);
        """)
        conn.executemany("insert into chat values (?,?)",[(1,45),(2,43),(3,45)])
        conn.executemany("insert into handle values (?,?)",[
            (1,"+17639990017"),(2,"+15050000001"),(3,"+15050000002")])
        conn.executemany("insert into chat_handle_join values (?,?)",[
            (1,1),(2,2),(2,3),(3,2)])
        conn.executemany("insert into message values (?,?)",[
            (1,"ben-1"),(2,"ben-2"),(3,"group-1"),(4,"other-1")])
        conn.executemany("insert into chat_message_join values (?,?)",[
            (1,1),(1,2),(2,3),(3,4)])
        conn.commit();conn.close()
        self.patches=[
            patch.object(refresh,"DB",self.db),
            patch.object(refresh,"STATE",self.base/"private"/"state.json"),
            patch.object(refresh,"VCF",self.base/"missing.vcf"),
            patch.object(refresh,"load_contacts",return_value={
                "us:7639990017":"Ben (185th ward)"
            })
        ]
        for p in self.patches:
            p.start();self.addCleanup(p.stop)

    def test_changed_address_hash_does_not_store_raw_phone(self):
        snap=refresh.snapshot({"us:7639990017":"Ben (185th ward)"})
        self.assertNotIn("Ben",str(snap))
        self.assertNotIn("7639990017",str(snap))
        self.assertEqual(len(snap),1)

    def test_direct_memberships_exclude_groups(self):
        conn=sqlite3.connect(self.db)
        result=refresh.matching_direct_chat_ids(
            conn,{"us:7639990017":"Ben (185th ward)",
                  "us:5050000001":"Other"})
        conn.close()
        self.assertEqual(result.get(1),"Ben (185th ward)")
        self.assertNotIn(2,result)
        self.assertIn(3,result)

    def test_preview_never_writes_metadata_or_cursor(self):
        result=refresh.refresh(max_messages=5,upload=False)
        self.assertEqual(result["submitted"],2)
        self.assertFalse(refresh.STATE.exists())

    def test_upload_resumes_from_acknowledged_cursor(self):
        sent=[]
        def send(url,key,rows):
            sent.extend(rows)
            return len(rows)
        with patch.object(refresh,"send",side_effect=send), \
             patch.object(refresh,"keychain_key",return_value="x"*40), \
             patch.dict(os.environ,{"MESSAGEMIND_SYNC_KEY":"x"*40}):
            a=refresh.refresh(max_messages=1,upload=True)
            self.assertFalse(a["complete"])
            b=refresh.refresh(max_messages=1,upload=True)
            self.assertTrue(b["complete"])
            self.assertEqual([s["guid"] for s in sent],["ben-2","ben-1"])
            self.assertEqual({s["contact_name"] for s in sent},{"Ben (185th ward)"})
            data=json.loads(refresh.STATE.read_text())
            self.assertIsNone(data["pending"])
            self.assertNotIn("Ben",refresh.STATE.read_text())
            # With unchanged Contacts, there is no duplicate upload.
            third=refresh.refresh(max_messages=1,upload=True)
            self.assertEqual(third["submitted"],0)
            self.assertEqual(len(sent),2)

    def test_rename_resends_only_local_direct_messages(self):
        sent=[]
        def send(url,key,rows):
            sent.extend(rows)
            return len(rows)
        with patch.object(refresh,"send",side_effect=send), \
             patch.object(refresh,"keychain_key",return_value="x"*40), \
             patch.dict(os.environ,{"MESSAGEMIND_SYNC_KEY":"x"*40}):
            refresh.refresh(max_messages=10,upload=True)
            sent.clear()
            with patch.object(refresh,"load_contacts",return_value={
                "us:7639990017":"Ben New Name"
            }):
                refresh.refresh(max_messages=10,upload=True)
        self.assertEqual(len(sent),2)
        self.assertEqual({s["contact_name"] for s in sent},{"Ben New Name"})

if __name__=="__main__":
    unittest.main()
