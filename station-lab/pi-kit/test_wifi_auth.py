"""WLAN detector/Wi-Fi saves use the app password; trusted setup links stay usable."""
import base64
from email.message import Message
import hashlib
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import detector_settings

spec = importlib.util.spec_from_file_location('wifi_auth_portal', Path(__file__).parent / 'wifi/portal.py')
portal = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {'server': SimpleNamespace(SITE=Path('/unused'), StationHandler=detector_settings.Handler,
                                                     ThreadingHTTPServer=detector_settings.ThreadingHTTPServer)}):
    spec.loader.exec_module(portal)


@unittest.skipUnless(hasattr(hashlib, 'scrypt'), 'requires OpenSSL scrypt')
class WifiPasswordTests(unittest.TestCase):
    def request(self, path, payload, password=None, usb=False):
        request = object.__new__(portal.Portal)
        request.path, request.server = path, SimpleNamespace(usb=usb)
        request.local_peer = request.local_host = lambda: True
        request.setup_link = lambda: False
        data = json.dumps(payload).encode()
        request.rfile = BytesIO(data)
        request.headers = Message()
        for name, value in {'Host':'birdatlas.local', 'Origin':'http://birdatlas.local',
                            'Content-Type':'application/json', 'Content-Length':str(len(data))}.items():
            request.headers[name] = value
        if password:
            request.headers['X-Bird-Atlas-Password'] = base64.b64encode(password.encode()).decode()
        replies = []
        request.send = request.respond = lambda status, mime, body, *extra: replies.append((status, json.loads(body)))
        request.send_error = lambda status: replies.append((status, {}))
        request.do_POST()
        return replies[-1]

    def test_same_verifier_protects_detector_and_wifi_without_changing_network_password(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(detector_settings, 'location', return_value=Path(temp)/'detector.json'), \
                patch.object(portal, 'state', return_value={'mode':'home'}), \
                patch.object(portal, 'request_change', return_value={'ok':True, 'message':'Joining'}) as change, \
                patch.object(detector_settings, 'write', return_value=detector_settings.profile()) as write:
            profile = detector_settings.profile()
            wifi = {'ssid':'Home', 'password':'unchanged-network-password', 'hidden':False}
            self.assertEqual(self.request('/api/wifi/join', wifi)[0], 503)
            self.assertEqual(self.request('/api/detector', profile)[0], 503)
            salt = b's'*16
            digest = hashlib.scrypt(b'app password', salt=salt, n=16384, r=8, p=1, dklen=32)
            (Path(temp)/'settings-password.scrypt').write_text(salt.hex()+':'+digest.hex())
            for path, payload in [('/api/wifi/join', wifi), ('/api/detector', profile)]:
                self.assertEqual(self.request(path, payload, 'wrong')[0], 401)
                self.assertEqual(self.request(path, payload, 'app password')[0], 202 if path.endswith('join') else 200)
            self.assertEqual(change.call_args.args[0], {**wifi, 'op':'join', 'local':True, 'setup':False})
            write.assert_called_once()
            (Path(temp)/'settings-password.scrypt').unlink()
            self.assertEqual(self.request('/api/wifi/join', wifi, usb=True)[0], 202)

    def test_station_rename_requires_the_same_password_and_preserves_network(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(detector_settings, 'location', return_value=Path(temp)/'detector.json'), \
                patch.object(portal, 'state', return_value={'mode':'home'}), \
                patch.object(portal, 'request_change', return_value={'ok':True, 'name':'garden', 'url':'http://garden.local'}) as change:
            salt = b's'*16
            digest = hashlib.scrypt(b'app password', salt=salt, n=16384, r=8, p=1, dklen=32)
            (Path(temp)/'settings-password.scrypt').write_text(salt.hex()+':'+digest.hex())
            self.assertEqual(self.request('/api/station/name', {'name':'garden'})[0], 401)
            self.assertEqual(self.request('/api/station/name', {'name':'garden'}, 'wrong')[0], 401)
            change.assert_not_called()
            self.assertEqual(self.request('/api/station/name', {'name':'garden'}, 'app password')[0], 202)
            self.assertEqual(change.call_args.args[0], {'name':'garden','op':'rename','local':True,'setup':False})


if __name__ == '__main__':
    unittest.main()
