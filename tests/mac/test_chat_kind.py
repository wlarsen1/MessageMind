"""Offline membership tests; synthetic iMessage chats, no real texts or network."""
import plistlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from mac.sync_mac import classify_chat, to_payload
from mac.backfill_chat_kind import read_page
from server.api import cloud_server


class ChatKindTests(unittest.TestCase):
    def test_membership_is_source_of_truth_not_group_title(self):
        self.assertEqual(classify_chat(43,["+12085550001"]),"group")
        self.assertEqual(classify_chat(0,["+12085550001","+12085550002"]),"group")
        self.assertEqual(classify_chat(0,["+12085550001"]),"direct")
        self.assertEqual(classify_chat(None,[]),"unknown")
        self.assertEqual(classify_chat(0,["+12085550001"],linked_chat_count=2),"unknown")

    def test_spotify_label_is_group_even_without_group_in_name(self):
        row=dict(guid="spotify-message",date=600000000000000000,
                 tapback=None,text="Test message",attributed_body=None,
                 sender="+12085550001",chat_style=0,
                 display_name="Spotify 🎧",chat_identifier="unrelated",
                 linked_chat_count=1,apple_id=123,is_from_me=0)
        result=to_payload(row,{},["+12085550001","+12085550002"])
        self.assertEqual(result["conversation"],"Spotify 🎧")
        self.assertEqual(result["chat_kind"],"group")
        self.assertEqual(result["body"],"Test message")

    def test_sync_preserves_chat_guid_and_archived_preview_title(self):
        archive = plistlib.dumps({"$objects": [
            "$null", {"$class": plistlib.UID(2), "title": plistlib.UID(3)},
            {"$classname": "LPLinkMetadata"}, "Compare Saratoga and SLO",
        ]}, fmt=plistlib.FMT_BINARY)
        row = dict(guid="preview", date=600000000000000000, tapback=None,
                   text="", attributed_body=None, sender="+12085550001",
                   chat_style=43, display_name="Family", chat_identifier="family",
                   linked_chat_count=1, apple_id=1, is_from_me=0,
                   chat_guid="iMessage;+;chat123", link_payload=archive)
        message = to_payload(row, {}, ["+12085550001"])
        self.assertEqual(message["chat_guid"], "iMessage;+;chat123")
        self.assertEqual(message["link_preview_title"], "Compare Saratoga and SLO")
        self.assertNotIn("chat_guid", to_payload({**row, "linked_chat_count": 2},
                                               {}, ["+12085550001"]))
        self.assertIsNone(to_payload({**row, "link_payload": b"invalid"},
                                     {}, ["+12085550001"]))

    def test_backfill_reads_only_guids_and_membership_fields(self):
        with sqlite3.connect(":memory:") as con:
            con.row_factory=sqlite3.Row
            con.executescript("""
                create table message (guid text, body text);
                create table chat (style integer);
                create table chat_message_join (message_id integer,chat_id integer);
                create table chat_handle_join (chat_id integer,handle_id integer);
                insert into chat(rowid,style) values (1,0),(2,43),(3,0);
                insert into message(rowid,guid,body) values
                  (1,'spotify','private-message-body-not-for-backfill'),
                  (2,'direct','other private body'),
                  (3,'unclassified','other body');
                insert into chat_message_join values (1,1),(2,2),(3,3);
                insert into chat_handle_join values
                  (1,101),(1,102),(1,103),(1,104),
                  (2,101),(3,101);
            """)
            rows=read_page(con,0,100)
            self.assertEqual(len(rows),3)
            self.assertNotIn("body",rows[0].keys())
            self.assertNotIn("sender",rows[0].keys())
            self.assertEqual(classify_chat(rows[0]["chat_style"],
                [None]*rows[0]["participant_count"],rows[0]["linked_chats"]),"group")
            self.assertEqual(classify_chat(rows[1]["chat_style"],
                [None]*rows[1]["participant_count"],rows[1]["linked_chats"]),"group")
            self.assertEqual(classify_chat(rows[2]["chat_style"],
                [None]*rows[2]["participant_count"],rows[2]["linked_chats"]),"direct")

    def test_unauthorized_metadata_endpoint_rejected(self):
        with patch.object(cloud_server,"SYNC","a"*40):
            r=cloud_server.app.test_client().post("/api/sync/chat-kind",
                json=[{"guid":"g","chat_kind":"group"}])
        self.assertEqual(r.status_code,401)

    def test_metadata_endpoint_allowlists_and_limits(self):
        calls=[]
        def fake_rest(path,method="GET",data=None,extra=None):
            calls.append((path,method,data))
            return 1
        with patch.object(cloud_server,"SYNC","a"*40), \
             patch.object(cloud_server,"rest",fake_rest):
            client=cloud_server.app.test_client()
            header={"X-Sync-Key":"a"*40}
            r=client.post("/api/sync/chat-kind",headers=header,json=[
                {"guid":"spotify","chat_kind":"group",
                 "body":"Never forward this text",
                 "sender":"Do not send this contact name"}
            ])
            self.assertEqual(r.status_code,200,r.get_json())
            self.assertEqual(r.get_json()["accepted"],1)
            self.assertEqual(calls,[
                ("rpc/mm_backfill_chat_kinds","POST",{
                    "p_items":[{"guid":"spotify","chat_kind":"group"}]})
            ])
            bad=client.post("/api/sync/chat-kind",headers=header,json=[
                {"guid":"g","chat_kind":"yes"}])
            self.assertEqual(bad.status_code,400)
            self.assertEqual(len(calls),1)
            large=client.post("/api/sync/chat-kind",headers=header,json=[
                {"guid":str(i),"chat_kind":"group"} for i in range(101)])
            self.assertEqual(large.status_code,400)
            self.assertEqual(len(calls),1)

    def test_existing_sync_batches_accept_classification(self):
        captured=[]
        def fake_rest(path,method="GET",data=None,extra=None):
            captured.append(data)
            return None
        row={"guid":"g1","apple_id":1,"timestamp":"2025-09-02T10:34:00+00:00",
             "direction":"Received","sender":"x","contact_name":"X",
             "conversation":"Spotify 🎧","body":"test","chat_kind":"group"}
        with patch.object(cloud_server,"SYNC","a"*40), \
             patch.object(cloud_server,"rest",fake_rest):
            client=cloud_server.app.test_client()
            headers={"X-Sync-Key":"a"*40}
            response=client.post("/api/sync",headers=headers,json=[row])
            self.assertEqual(response.status_code,200,response.get_json())
            self.assertEqual(captured[0][0]["chat_kind"],"group")
            bad=client.post("/api/sync",headers=headers,
                            json=[dict(row,chat_kind="direct,group")])
            self.assertEqual(bad.status_code,400)


if __name__=="__main__":
    unittest.main()
