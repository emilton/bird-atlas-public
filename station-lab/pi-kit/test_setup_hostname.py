"""Test the initial HTML link without running JavaScript or changing a radio."""
from html.parser import HTMLParser
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
HERE=Path(os.environ.get('BIRD_ATLAS_TEST_WIFI_DIR',str(Path(__file__).resolve().parent/'wifi')))
class Anchor(HTMLParser):
 def __init__(self):super().__init__();self.href=None;self.text='';self.inside=False
 def handle_starttag(self,tag,attrs):
  values=dict(attrs)
  if tag=='a' and values.get('id')=='setup-station-link':self.href=values['href'];self.inside=True
 def handle_endtag(self,tag):
  if tag=='a':self.inside=False
 def handle_data(self,data):
  if self.inside:self.text+=data
class SetupHostnameTests(unittest.TestCase):
 def render(self,hostname,head=False):
  spec=importlib.util.spec_from_file_location('setup_hostname_portal',HERE/'portal.py');module=importlib.util.module_from_spec(spec)
  stubs={'server':SimpleNamespace(SITE=Path('/unused'),StationHandler=object,ThreadingHTTPServer=object),'detector_settings':SimpleNamespace(PORT=8765,password_authorization=lambda *a,**k:None),'native_web':SimpleNamespace(guard=lambda *a,**k:False)}
  with patch.dict(sys.modules,stubs):spec.loader.exec_module(module)
  handler=module.Portal();handler.path='/setup';handler.server=SimpleNamespace(usb=False);handler.local_peer=handler.local_host=lambda:True
  captured=[];handler.respond=lambda *args:captured.append(args)
  with patch.dict(sys.modules,{'native_web':stubs['native_web']}),patch.object(module.socket,'gethostname',return_value=hostname):handler.serve_page(head)
  self.assertEqual(captured[0][0],200);parser=Anchor();parser.feed(captured[0][2].decode());return parser,captured[0]
 def test_initial_pilot_link_matches_actual_hostname_without_javascript(self):
  link,_=self.render('pond-station');self.assertEqual(link.href,'http://pond-station.local/');self.assertEqual(link.text,link.href)
 def test_initial_garden_link_remains_short_hostname(self):
  link,_=self.render('garden');self.assertEqual(link.href,'http://garden.local/')
 def test_renamed_station_is_rendered_before_async_wifi_state(self):
  link,_=self.render('garden-birds');self.assertEqual(link.href,'http://garden-birds.local/')
 def test_existing_local_suffix_is_not_duplicated(self):
  link,_=self.render('garden-birds.local');self.assertEqual(link.href,'http://garden-birds.local/')
 def test_head_uses_the_same_rendered_document(self):
  link,result=self.render('pond-station',True);self.assertEqual(link.href,'http://pond-station.local/');self.assertIs(result[3],True)
if __name__=='__main__':unittest.main()
