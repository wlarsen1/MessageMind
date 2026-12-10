"""Offline tests for the authenticated read-only conversation viewer.
No live credentials, user messages or third-party requests.
"""
import unittest
from flask import Flask
from server.retrieval.conversation_viewer import register_conversation_viewer

A = {"guid": "message-A", "timestamp": "2026-11-06T11:00:00+00:00",
     "direction": "Received", "sender": "contact", "contact_name": "Alex",
     "conversation": "Alex", "body": "Where are we meeting?", "is_anchor": True}
B = {"guid": "message-B", "timestamp": "2026-11-06T11:02:00+00:00",
     "direction": "Sent", "sender": "", "contact_name": "Alex",
     "conversation": "Alex", "body": "At the park", "is_anchor": False}

class ConversationViewerTests(unittest.TestCase):
    def test_owner_login_required(self):
        app = Flask("unauthorized")
        def no_calls(*args, **kwargs):
            raise AssertionError("Unauthorized request made DB call")
        register_conversation_viewer(app, lambda: False, no_calls)
        r = app.test_client().post("/api/conversation/page",
            json={"anchor_guid": "message-A"})
        self.assertEqual(r.status_code, 401)

    def test_invalid_mode_and_cursor_rejected(self):
        app = Flask("invalid")
        def no_calls(*args, **kwargs):
            raise AssertionError("Invalid request made DB call")
        register_conversation_viewer(app, lambda: True, no_calls)
        client = app.test_client()
        for body in (
            {"anchor_guid": ""},
            {"anchor_guid": "message-A", "mode": "delete"},
            {"anchor_guid": "message-A", "mode": "older"},
            {"anchor_guid": "message-A", "mode": "newer", "cursor_guid": ""},
            {"anchor_guid": "message-A\n", "mode": "around"},
        ):
            self.assertEqual(client.post("/api/conversation/page", json=body).status_code, 400)

    def test_around_uses_bounded_service_role_rpc(self):
        app = Flask("around")
        calls = []
        def rest(path, method, payload):
            calls.append((path,method,payload))
            return [A,B]
        register_conversation_viewer(app, lambda: True, rest)
        r = app.test_client().post("/api/conversation/page",
            json={"anchor_guid": "message-A", "mode": "around"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["messages"][0]["guid"], "message-A")
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][0], "rpc/mm_conversation_page")
        self.assertEqual(calls[0][2]["p_page_size"],15)
        self.assertIsNone(calls[0][2]["p_cursor_guid"])

    def test_pagination_passes_anchor_and_cursor(self):
        app = Flask("paging")
        seen=[]
        def rest(path,method,payload):
            seen.append(payload)
            return [B]
        register_conversation_viewer(app,lambda: True,rest)
        r=app.test_client().post("/api/conversation/page",
            json={"anchor_guid":"message-A","mode":"newer","cursor_guid":"message-B"})
        self.assertEqual(r.status_code,200)
        self.assertEqual(seen[0]["p_mode"],"newer")
        self.assertEqual(seen[0]["p_anchor_guid"],"message-A")
        self.assertEqual(seen[0]["p_cursor_guid"],"message-B")

    def test_unknown_anchor_and_upstream_failures(self):
        app = Flask("notfound")
        register_conversation_viewer(app, lambda: True, lambda *a,**k: [])
        r=app.test_client().post("/api/conversation/page",
            json={"anchor_guid": "not-there"})
        self.assertEqual(r.status_code,404)
        app2=Flask("sqlerror")
        def failing(*a,**k):
            raise ValueError("Upstream request failed: 500")
        register_conversation_viewer(app2,lambda: True,failing)
        e=app2.test_client().post("/api/conversation/page",
            json={"anchor_guid":"message-A"})
        self.assertEqual(e.status_code,503)
        self.assertNotIn("SELECT",e.get_json()["error"])

if __name__=="__main__":
    unittest.main()
