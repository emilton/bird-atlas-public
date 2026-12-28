"""Phone-facing HTTP setup and authorization, without changing a real radio."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

sys.path[:0] = [str(Path(__file__).parent/'wifi'), str(Path(__file__).parent/'atlas-site')]
import portal
import native_push
import native_web


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PhonePortalTests(unittest.TestCase):
    def setUp(self):
        class Phone(portal.Portal):
            def local_peer(self): return True
            def local_host(self): return self.headers.get('Host') == 'garden.local'
            def setup_link(self): return self.server.hotspot
            def log_message(self, *args): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Phone)
        self.server.usb, self.server.hotspot = False, True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.client = build_opener(ProxyHandler({}), NoRedirect())
        self.change = self.enterContext(patch.object(portal, 'request_change', return_value={'ok':True,'message':'Joining home Wi-Fi. Open http://garden.local/.'}))
        self.enterContext(patch.object(portal, 'state', side_effect=lambda:{'mode':'hotspot' if self.server.hotspot else 'home','networks':['Home'],'message':''}))
        self.enterContext(patch.object(native_web, 'machine_request', return_value=False))
        self.enterContext(patch.object(native_web, 'signed_in', return_value=False))
        self.enterContext(patch.object(native_push, 'public_origin', return_value='https://station.test.ts.net'))

    def close(self):
        self.server.shutdown(); self.thread.join(); self.server.server_close()

    def request(self, path='/', body=None, method=None, origin='http://garden.local'):
        headers={'Host':'garden.local','Origin':origin,'Content-Type':'application/json'}
        request=Request('http://127.0.0.1:'+str(self.server.server_port)+path,
                        json.dumps(body).encode() if body is not None else None, headers, method=method)
        try: return self.client.open(request, timeout=5)
        except HTTPError as error: return error

    def test_hotspot_opens_simple_setup_and_offline_choice(self):
        with self.request() as response:
            self.assertEqual(response.code,302)
            self.assertEqual(response.headers['Location'],'/setup')
        with self.request('/setup') as response:
            html=response.read().decode()
            self.assertEqual(response.code,200)
            self.assertIn('Use Bird Atlas now',html)
            self.assertIn('Join home Wi-Fi',html)
            self.assertNotIn('id="station-name-form"',html)
        with self.request('/setup', method='HEAD') as response:
            self.assertEqual(response.read(),b'')
            self.assertGreater(int(response.headers['Content-Length']),100)

    def test_captive_probe_opens_setup_and_home_network_still_requires_login(self):
        with self.request('/generate_204') as response:
            self.assertEqual(response.headers['Location'],'http://192.168.4.1/setup')
        self.server.hotspot=False
        with self.request('/setup') as response:
            self.assertEqual(response.code,303)
            self.assertTrue(response.headers['Location'].startswith('/login?next='))

    def test_cross_origin_wifi_writes_are_rejected_and_valid_setup_is_forwarded(self):
        body={'ssid':'Home','password':'test-password','hidden':False}
        with self.request('/api/wifi/join',body,origin='https://elsewhere.test') as response:
            self.assertEqual(response.code,403)
        self.change.assert_not_called()
        with self.request('/api/wifi/join',body) as response:
            self.assertEqual(response.code,202)
        self.assertEqual(self.change.call_args.args[0],{**body,'op':'join','local':True,'setup':True})


if __name__ == '__main__':
    unittest.main()
