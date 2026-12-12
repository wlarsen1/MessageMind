"""Smoke tests for the Render entry point and public asset URLs."""

import re
import unittest
from unittest.mock import patch

from cloud_server import app


class WebAssetsTests(unittest.TestCase):
    def test_stylesheet_images_load_under_the_application_security_policy(self):
        with app.test_client() as client:
            with client.get('/style.css') as stylesheet:
                self.assertIn("default-src 'self'",stylesheet.headers['Content-Security-Policy'])
                images=re.findall(r'url\([\"\']?([^\"\')]+)',stylesheet.get_data(as_text=True))
            self.assertTrue(images)
            for image in images:
                with self.subTest(image=image):
                    self.assertTrue(image.startswith('/') and not image.startswith('//'))
                    with client.get(image) as response:
                        self.assertEqual(response.status_code,200)
                        self.assertTrue(response.mimetype.startswith('image/'))

    def test_health_exposes_only_a_valid_deployed_revision(self):
        with app.test_client() as client:
            with patch.dict('os.environ',{'RENDER_GIT_COMMIT':'a'*40,'PRIVATE_VALUE':'not-public'}):
                self.assertEqual(client.get('/health').get_json(),dict(status='ok',revision='a'*40))
            with patch.dict('os.environ',{'RENDER_GIT_COMMIT':'not-a-commit'}):
                self.assertEqual(client.get('/health').get_json(),dict(status='ok'))

    def test_render_entry_point_serves_the_browser_app(self):
        with app.test_client() as client:
            for path in ("/", "/app.js", "/style.css", "/manifest.webmanifest", "/icon.svg", "/dropdown-chevron.svg"):
                with self.subTest(path=path), client.get(path) as response:
                    self.assertEqual(response.status_code, 200)
            with client.get("/cloud_server.py") as response:
                self.assertEqual(response.status_code, 404)
