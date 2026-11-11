"""Smoke tests for the Render entry point and public asset URLs."""

import unittest

from cloud_server import app


class WebAssetsTests(unittest.TestCase):
    def test_render_entry_point_serves_the_browser_app(self):
        with app.test_client() as client:
            for path in ("/", "/app.js", "/style.css", "/manifest.webmanifest", "/icon.svg"):
                with self.subTest(path=path), client.get(path) as response:
                    self.assertEqual(response.status_code, 200)
            with client.get("/cloud_server.py") as response:
                self.assertEqual(response.status_code, 404)
