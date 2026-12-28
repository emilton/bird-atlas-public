from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.request import build_opener,HTTPCookieProcessor,Request,urlopen
from urllib.error import HTTPError
import json,os,tempfile,threading,unittest
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import patch
import image_defaults,native_web

class NativeWebTests(unittest.TestCase):
 def test_only_an_explicit_local_container_peer_is_trusted(self):
  handler=SimpleNamespace(public_web=False,client_address=('172.21.0.1',1234),connection=Mock(),headers={'X-Atlas-Owner':'1'})
  handler.connection.getsockname.return_value=('172.21.0.2',8765)
  with patch.dict(os.environ,{},clear=True):self.assertFalse(native_web.machine_request(handler))
  with patch.dict(os.environ,{'BIRD_ATLAS_LOCAL_PROXY':'172.21.0.1'}):
   self.assertTrue(native_web.machine_request(handler))
   handler.client_address=('172.21.0.3',1234);self.assertFalse(native_web.machine_request(handler))
   handler.client_address=('172.21.0.1',1234);handler.public_web=True;self.assertFalse(native_web.machine_request(handler))
 def test_shared_login_requires_the_requested_user_and_authorizes_a_signed_browser_session(self):
  with tempfile.TemporaryDirectory()as temp:
   password = 'test website password'
   with patch.dict(os.environ, {'XDG_CONFIG_HOME': temp}), patch('detector_settings.getpass', return_value=password):
    directory = image_defaults.web()
   verify = native_web.Verifier(directory)
   class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def local_host(self):return True
    def do_POST(self):native_web.login(self)
    def do_GET(self):
     if native_web.guard(self):return
     self.send_response(200);self.end_headers();self.wfile.write(b'settings')
   with ThreadingHTTPServer(('127.0.0.1',0),Handler)as server,patch.object(native_web,'verifier',return_value=verify),patch.object(native_web,'machine_request',return_value=False):
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base='http://127.0.0.1:'+str(server.server_port);client=build_opener(HTTPCookieProcessor(CookieJar()))
    def login(user,password,origin=None):
     req=Request(base+'/auth/login',json.dumps({'username':user,'password':password}).encode(),headers={'Origin':origin or base,'Content-Type':'application/json'})
     try:return client.open(req)
     except HTTPError as e:return e
    self.assertEqual(login('other',password).code,401)
    self.assertEqual(login(native_web.USERNAME,'wrong').code,401)
    self.assertEqual(login(native_web.USERNAME,password,'http://elsewhere').code,403)
    response=login(native_web.USERNAME,password);self.assertEqual(response.status,200)
    only=Request(base+'/auth/login',json.dumps({'password':password}).encode(),headers={'Origin':base,'Content-Type':'application/json'})
    self.assertEqual(urlopen(only).status,200)
    self.assertIn('HttpOnly',response.headers['Set-Cookie']);self.assertIn('SameSite=Strict',response.headers['Set-Cookie'])
    self.assertEqual(client.open(base+'/birds/atlas/settings.html').read(),b'settings')
    server.shutdown();thread.join()

if __name__=='__main__':unittest.main()
