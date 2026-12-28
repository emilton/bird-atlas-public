"""Exercise the internet boundary with real HTTP requests over loopback."""
from email.message import Message
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import detector_settings
import native_online
import native_push
import native_web
import online_setup


class PreparationTests(unittest.TestCase):
    def test_handoff_requires_a_tagged_nonexpiring_identity_and_derives_its_address(self):
        status = {'BackendState': 'Running', 'Self': {'DNSName': 'station.test.ts.net.',
                  'Tags': ['tag:bird-atlas-station'], 'KeyExpiry': '0001-01-01T00:00:00Z'}}
        self.assertEqual(online_setup.identity(status), 'https://station.test.ts.net')
        for changed in ({'Tags': []}, {'KeyExpiry': '2027-06-01T00:00:00Z'}, {'DNSName': 'http://elsewhere'}):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                online_setup.identity({**status, 'Self': {**status['Self'], **changed}})
        with self.assertRaises(RuntimeError):
            online_setup.identity({**status, 'BackendState': 'NeedsLogin'})

    def test_unprepared_and_configured_stations_keep_their_own_origin(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(Path, 'home', return_value=Path(temp)):
            self.assertEqual(native_push.public_origin(), '')
            config = Path(temp) / '.config/bird-atlas/alerts.json'
            config.parent.mkdir(parents=True)
            config.write_text('{"origin":"https://station.test.ts.net/"}')
            self.assertEqual(native_push.public_origin(), 'https://station.test.ts.net')
            for value in ('http://station.local', 'https://user:pass@station.test.ts.net', 'https://station.test.ts.net/path'):
                config.write_text(json.dumps({'origin': value}))
                with self.subTest(value=value), self.assertRaises(ValueError):
                    native_push.public_origin()

    def test_tunnel_requests_never_receive_local_machine_exemptions(self):
        handler = type('Request', (), {'public_web': True})()
        self.assertFalse(native_web.machine_request(handler))
        units = online_setup.gateway_units()
        self.assertIn('ListenStream=127.0.0.1:18769', units[online_setup.SOCKET])
        self.assertIn('current/native_online.py', units[online_setup.SERVICE])

    def activation(self, healthy):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            base, units = home / 'releases', home / 'units'
            release = base / 'current'
            release.mkdir(parents=True)
            (release / 'native_online.py').touch()
            units.mkdir()
            (units / online_setup.SERVICE).write_text('previous service')
            config = home / '.config/bird-atlas/alerts.json'
            config.parent.mkdir(parents=True)
            config.write_text('{"origin":"https://previous.test","keep":"setting"}\n')
            prior_config = config.read_text()
            (config.parent / 'web-access').mkdir()
            (config.parent / 'web-access/check-token').touch()
            status = {'BackendState': 'Running', 'Self': {'DNSName': 'station.test.ts.net',
                      'Tags': ['tag:bird-atlas-station'], 'KeyExpiry': None}}
            def output(*args):
                return json.dumps({} if 'funnel' in args else status)
            with patch.object(Path, 'home', return_value=home), \
                 patch.object(online_setup, 'BASE', base), patch.object(online_setup, 'UNITS', units), \
                 patch.object(online_setup, 'output', side_effect=output), \
                 patch.object(online_setup, 'unit_state', return_value={'UnitFileState': 'enabled', 'ActiveState': 'active'}), \
                 patch.object(online_setup, 'run') as run, patch.object(online_setup.subprocess, 'run'), \
                 patch.object(online_setup, 'check_gateway', side_effect=None if healthy else RuntimeError('gateway failed')):
                if healthy:
                    online_setup.activate()
                    self.assertEqual(json.loads(config.read_text()), {'origin': 'https://station.test.ts.net', 'keep': 'setting'})
                    self.assertTrue((units / online_setup.SOCKET).is_file())
                else:
                    with self.assertRaisesRegex(RuntimeError, 'gateway failed'):
                        online_setup.activate()
                    self.assertEqual(config.read_text(), prior_config)
                    self.assertEqual((units / online_setup.SERVICE).read_text(), 'previous service')
                    self.assertFalse((units / online_setup.SOCKET).exists())
                    run.assert_any_call('systemctl', '--user', 'start', online_setup.SERVICE)
            record = json.loads(next((base / 'backups').glob('online-before-*/previous.json')).read_text())
            self.assertFalse(record['verified'])  # Public HTTPS and phone delivery are separate checks.
            self.assertEqual(record.get('gateway_verified', False), healthy)

    def test_failed_gateway_activation_restores_configuration_and_running_service(self):
        self.activation(False)

    def test_successful_local_activation_preserves_settings_and_records_pending_public_verification(self):
        self.activation(True)


@unittest.skipUnless(hasattr(hashlib, 'scrypt'), 'requires OpenSSL scrypt')
class OnlineBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        access = root / 'access'
        access.mkdir()
        salt = b'x' * 16
        digest = hashlib.scrypt(b'fixture password', salt=salt, n=16384, r=8, p=1, dklen=32)
        (access / 'password.scrypt').write_text(salt.hex() + ':' + digest.hex())
        (access / 'check-token').write_text('fixture signing key with sufficient length')
        self.verify_patch = patch.object(native_web, 'verifier', return_value=native_web.Verifier(access))
        self.verify_patch.start()
        self.addCleanup(self.verify_patch.stop)
        self.profile_patch = patch.object(detector_settings, 'location', return_value=root / 'detector.json')
        self.profile_patch.start()
        self.addCleanup(self.profile_patch.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), native_online.OnlineHandler)
        self.server.public_origin, self.server.usb = 'https://station.test.ts.net', False
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.client = build_opener(ProxyHandler({}), online_setup.NoRedirect())

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, path='/api/detector', body=None, **headers):
        headers = {'Host': 'station.test.ts.net', **headers}
        if body is not None:
            headers = {'Origin': self.server.public_origin, 'Content-Type': 'application/json', **headers}
        request = Request('http://127.0.0.1:' + str(self.server.server_port) + path,
                          json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            return self.client.open(request, timeout=5)
        except HTTPError as error:
            return error

    def login(self):
        return self.request('/auth/login', {'password': 'fixture password'})

    def test_loopback_and_forged_owner_headers_do_not_bypass_signin(self):
        for headers in ({}, {'X-Atlas-Owner': '1', 'X-Forwarded-For': '127.0.0.1'}):
            with self.request(**headers) as response:
                self.assertEqual(response.code, 401)
        with self.request('/birds/') as response:
            self.assertEqual(response.code, 303)
            self.assertTrue(response.headers['Location'].startswith('/login?next='))

    def test_https_login_sets_a_secure_cookie_and_opens_settings_api(self):
        with self.login() as response:
            self.assertEqual(response.code, 200)
            cookie = response.headers['Set-Cookie']
            for attribute in ('Secure', 'HttpOnly', 'SameSite=Strict'):
                self.assertIn(attribute, cookie)
        with self.request(Cookie=cookie.split(';', 1)[0]) as response:
            self.assertEqual(response.code, 200)
            self.assertEqual(json.load(response)['window_s'], 3)

    def test_cross_origin_and_wrong_host_login_are_rejected(self):
        body = {'password': 'fixture password'}
        for headers in ({'Origin': 'https://elsewhere.test'}, {'Origin': 'http://station.test.ts.net'},
                        {'Host': '127.0.0.1'}, {'Origin': 'null'}):
            with self.subTest(headers=headers), self.request('/auth/login', body, **headers) as response:
                self.assertEqual(response.code, 403)

    def test_push_enrollment_requires_a_signed_in_browser(self):
        with self.request('/api/push/subscribe', {}) as response:
            self.assertEqual(response.code, 401)
        with self.login() as response:
            cookie = response.headers['Set-Cookie'].split(';', 1)[0]
        calls = []
        def relay(handler):
            calls.append((handler.trusted_settings_link(), handler.headers['Origin']))
            handler.send(200, 'application/json', b'{}')
        with patch.object(native_push, 'relay', side_effect=relay):
            with self.request('/api/push/subscribe', {}, Cookie=cookie) as response:
                self.assertEqual(response.code, 200)
        self.assertEqual(calls, [(True, 'http://station.test.ts.net')])


if __name__ == '__main__':
    unittest.main()
