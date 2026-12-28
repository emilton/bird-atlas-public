"""A dashboard check must reject broken settings and split mode state."""
import json
import unittest
from unittest.mock import patch
import dashboard_release as release

class SettingsParityTests(unittest.TestCase):
    def check(self, mismatch=None):
        profile={'window_s':3,'overlap_s':.75,'threshold':.80,'species_thresholds':{}}
        mode={'embedded':False,'microphone':'primary'}
        def read(url):
            value=dict(mode if 'station-mode=1' in url else profile)
            if url.endswith('api/detector?display=1'):
                value={'horizontal':True}
                if mismatch=='display' and url.startswith('http://private/'):value['horizontal']=False
                if mismatch=='number':value['horizontal']=1
                if mismatch=='missing':value={}
            if mismatch=='profile' and url=='http://private/api/detector':value['threshold']=.85
            if mismatch=='mode' and url=='http://private/api/detector?station-mode=1':value['embedded']=True
            if mismatch=='denied' and url.endswith('api/detector'):value={'error':'Sign in to continue'}
            return 200,json.dumps(value).encode()
        with patch.object(release,'read',side_effect=read):
            return release.verify_settings('http://public/','http://private/birds/',display=True)
    def test_matching_detector_and_both_mode_apis_pass(self):
        self.assertEqual(self.check(),{'embedded':False,'microphone':'primary'})
    def test_rejects_auth_error_profile_drift_and_split_modes(self):
        for mismatch in ('denied','profile','mode','display','number','missing'):
            with self.subTest(mismatch=mismatch),self.assertRaises(RuntimeError):self.check(mismatch)
