"""Offline tests: safe Supabase error diagnostics reveal codes, never message text."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from flask import Flask

from server.api import cloud_server
from server.api.semantic_search import safe_error


class UpstreamErrorTests(unittest.TestCase):
    def fake_httperror(self, code, payload):
        return HTTPError(
            url="https://example.invalid/rest/v1/rpc/mm_answer_search",
            code=code, msg="upstream HTTP error", hdrs={},
            fp=io.BytesIO(json.dumps(payload).encode("utf8"))
        )

    def test_structured_postgres_code_kept_not_error_details(self):
        body={
            "code":"57014",
            "message":"canceling statement due to statement timeout",
            "details":"PRIVATE MESSAGE TEXT 2026",
            "hint":"PRIVATE CONTACT NAME"
        }
        error=self.fake_httperror(500,body)
        with patch.object(cloud_server.urllib.request,"urlopen",side_effect=error):
            with self.assertRaises(ValueError) as exc:
                cloud_server.request_json("https://example.invalid",method="POST",data={})
        self.assertIn("Upstream request failed: 500 [code:57014]",str(exc.exception))
        self.assertNotIn("PRIVATE",str(exc.exception))
        with Flask("safe-error-test").app_context():
            result,http=safe_error("supabase_answer_search",exc.exception)
        self.assertEqual(http,503)
        self.assertEqual(result.get_json()["upstream_code"],"57014")
        self.assertNotIn("PRIVATE",json.dumps(result.get_json()))

    def test_postgrest_machine_error_code(self):
        error=self.fake_httperror(500,{"code":"PGRSTX00","message":"SECRET"})
        with patch.object(cloud_server.urllib.request,"urlopen",side_effect=error):
            with self.assertRaises(ValueError) as exc:
                cloud_server.request_json("https://example.invalid")
        self.assertIn("[code:PGRSTX00]",str(exc.exception))
        self.assertNotIn("SECRET",str(exc.exception))

    def test_invalid_or_arbitrary_error_code_is_discarded(self):
        error=self.fake_httperror(500,{
            "code":"A message containing a phone number +15550101010",
            "message":"private"
        })
        with patch.object(cloud_server.urllib.request,"urlopen",side_effect=error):
            with self.assertRaises(ValueError) as exc:
                cloud_server.request_json("https://example.invalid")
        self.assertEqual(str(exc.exception),"Upstream request failed: 500")

    def test_rpc_log_records_only_sanitized_function_status_and_code(self):
        with (patch.object(cloud_server,"URL","https://example.invalid"),
              patch.object(cloud_server,"SECRET","fake-test-secret"),
              patch.object(cloud_server,"request_json",
                           side_effect=ValueError("Upstream request failed: 500 [code:57014]")),
              self.assertLogs(cloud_server.app.logger,level="WARNING") as logged):
            with self.assertRaises(ValueError):
                cloud_server.rest("rpc/mm_hybrid_answer_search","POST",
                                  {"query_embedding":"PRIVATE-EMBEDDING",
                                   "contact_filter":"PRIVATE PERSON"})
        log=" ".join(logged.output)
        self.assertIn("rpc=mm_hybrid_answer_search",log)
        self.assertIn("http=500",log)
        self.assertIn("code=57014",log)
        self.assertNotIn("PRIVATE",log)
        self.assertNotIn("fake-test-secret",log)

    def test_raw_error_information_never_leaks_via_server_answer(self):
        with Flask("safe-error-test").app_context():
            data,status=safe_error("supabase_answer_search",ValueError(
                "Upstream request failed: 500 [code:42P01] PRIVATE BODY"))
        self.assertEqual(status,503)
        self.assertEqual(data.get_json()["upstream_code"],"42P01")
        self.assertNotIn("PRIVATE",json.dumps(data.get_json()))


if __name__=="__main__":
    unittest.main()
