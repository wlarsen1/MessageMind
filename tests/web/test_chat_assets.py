"""New modules use the existing private app's explicit static-file allowlist."""
import unittest
from server.api.cloud_server import app

class ChatAssetTests(unittest.TestCase):
    def test_chat_modules_are_served_with_script_mime_and_security_headers(self):
        client=app.test_client()
        for name in ('transport','state','controller','view','scroll','dom','icons','answer','evidence','trace'):
            response=client.get('/chat/'+name+'.mjs')
            self.assertEqual(response.status_code,200)
            self.assertIn(response.mimetype,{'text/javascript','application/javascript'})
            self.assertIn("script-src 'self'",response.headers['Content-Security-Policy'])
            response.close()
        for name in ('insights','conversation'):
            response=client.get('/features/'+name+'.mjs')
            self.assertEqual(response.status_code,200)
            self.assertIn(response.mimetype,{'text/javascript','application/javascript'})
            response.close()
        self.assertEqual(client.get('/features/unknown.mjs').status_code,404)
        self.assertEqual(client.get('/features/../../.env').status_code,404)
        css=client.get('/chat/chat.css')
        self.assertEqual(css.status_code,200)
        self.assertEqual(css.mimetype,'text/css')
        css.close()
        self.assertEqual(client.get('/chat/unknown.mjs').status_code,404)
        self.assertEqual(client.get('/chat/../../.env').status_code,404)
