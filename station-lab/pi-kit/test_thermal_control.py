"""Temperature control must be embedded-only and restore only its own quota."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import station_mode
import thermal_control
import thermal_settings


class ThermalPreferences(unittest.TestCase):
    def test_embedded_authority_conflicts_and_private_persistence(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'XDG_CONFIG_HOME':temp}), \
                patch.object(thermal_settings, 'supported', return_value=True):
            station_mode.write({'embedded':False,'microphone':'primary'})
            wanted={'enabled':True,'target_c':60}
            with self.assertRaisesRegex(RuntimeError,'only in Embedded'):
                thermal_settings.write(wanted)
            self.assertFalse(thermal_settings.location().exists())
            station_mode.write({'embedded':True,'microphone':'primary'})
            mode_before=station_mode.location().read_bytes()
            revision=thermal_settings.revision(thermal_settings.read())
            self.assertEqual(thermal_settings.write(wanted,revision),wanted)
            self.assertEqual(thermal_settings.location().stat().st_mode & 0o777,0o600)
            self.assertEqual(station_mode.location().read_bytes(),mode_before)
            with self.assertRaises(thermal_settings.Changed):
                thermal_settings.write({'enabled':False,'target_c':65},revision)
            station_mode.write({'embedded':False,'microphone':'primary'})
            self.assertEqual(thermal_settings.read(),wanted)

    def test_invalid_and_unsupported_preferences_never_write(self):
        for target in (True,44,81,float('nan'),float('inf'),'65'):
            with self.assertRaises(ValueError):thermal_settings.validate({'enabled':True,'target_c':target})
        with patch.object(thermal_settings,'supported',return_value=False):
            with self.assertRaises(RuntimeError):thermal_settings.write(dict(thermal_settings.DEFAULT))


class GroupCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.unit = 'bird-atlas-recorder@test.service'
        self.parent = self.root / 'system.slice'
        self.directory = self.parent / self.unit
        self.directory.mkdir(parents=True)
        (self.parent / 'cgroup.controllers').write_text('cpu io pids\n')
        (self.parent / 'cgroup.subtree_control').write_text('pids\n')

    def query(self, active='active', group=None):
        raw = 'ActiveState=' + active + '\nControlGroup=' + (group or '/system.slice/' + self.unit) + '\n'
        with patch.object(thermal_control.subprocess, 'check_output', return_value=raw):
            return thermal_control.group_target(self.unit, root=self.root)

    def test_running_recorder_without_delegated_cpu_is_unavailable_not_waiting(self):
        path, unavailable = self.query()
        self.assertIsNone(path)
        self.assertEqual(unavailable['reason'], 'cpu_controller_not_enabled')
        self.assertNotIn('Waiting', unavailable['state'])
        controller = thermal_control.Controller(self.unit, self.root / 'owned', root=self.root, boot=lambda:'boot', cores=4)
        status = controller.tick(embedded=True, preferences={'enabled':True,'target_c':65},
                                 path=path, temperature=50, unavailable=unavailable)
        self.assertFalse(status['available'])
        self.assertFalse(status['limiting'])

    def test_inactive_recorder_waits_but_active_cpu_interface_is_available(self):
        self.assertEqual(self.query(active='inactive'), (None, None))
        target = self.directory / 'cpu.max'; target.write_text('max 100000\n')
        self.assertEqual(self.query(), (target.resolve(), None))

    def test_unexpected_control_group_is_not_treated_as_the_recorders_quota(self):
        for group in ('', '/', '/system.slice/another.service', '/../../outside'):
            raw = 'ActiveState=active\nControlGroup=' + group + '\n'
            with patch.object(thermal_control.subprocess, 'check_output', return_value=raw):
                path, unavailable = thermal_control.group_target(self.unit, root=self.root)
            self.assertIsNone(path)
            self.assertEqual(unavailable['reason'], 'cpu_group_missing')

    def test_missing_service_state_is_a_query_failure(self):
        with patch.object(thermal_control.subprocess, 'check_output', return_value=''):
            with self.assertRaises(ValueError):
                thermal_control.group_target(self.unit, root=self.root)

    def test_stopped_or_unavailable_lookup_is_cached_and_recovers_after_retry(self):
        now = [0]
        unavailable = {'state':'Unavailable','reason':'cpu_controller_not_enabled'}
        target = self.directory / 'cpu.max'; target.write_text('max 100000\n')
        lookup = Mock(side_effect=[(None, unavailable), (target, None)])
        cache = thermal_control.TargetCache(self.unit, lookup=lookup, clock=lambda:now[0])
        self.assertEqual(cache.read(), (None, unavailable))
        for now[0] in (1, 2, 4, 9.9): self.assertEqual(cache.read(), (None, unavailable))
        self.assertEqual(lookup.call_count, 1)
        now[0] = 10
        self.assertEqual(cache.read(), (target, None))
        self.assertEqual(lookup.call_count, 2)

    def test_replacement_group_is_rediscovered_without_waiting_for_cache(self):
        old = self.directory / 'cpu.max'; old.write_text('max 100000\n')
        replacement = self.root / 'replacement'; replacement.write_text('max 100000\n')
        lookup = Mock(side_effect=[(old, None), (replacement, None)])
        cache = thermal_control.TargetCache(self.unit, lookup=lookup, clock=lambda:1)
        self.assertEqual(cache.read()[0], old)
        old.unlink()
        self.assertEqual(cache.read()[0], replacement)
        self.assertEqual(lookup.call_count, 2)

    def test_ipc_failure_is_reported_and_not_repeated_every_control_tick(self):
        now = [0]
        lookup = Mock(side_effect=[subprocess.TimeoutExpired(['systemctl'], 10), (None, None)])
        cache = thermal_control.TargetCache(self.unit, lookup=lookup, clock=lambda:now[0])
        path, unavailable = cache.read()
        self.assertIsNone(path)
        self.assertEqual(unavailable['reason'], 'cpu_group_query_failed')
        now[0] = 2
        self.assertEqual(cache.read(), (path, unavailable))
        self.assertEqual(lookup.call_count, 1)
        now[0] = 10
        self.assertEqual(cache.read(), (None, None))


class CPUControllerEnablementTests(unittest.TestCase):
    def settings(self, weight, *, loaded='loaded', returncode=0):
        result = subprocess.CompletedProcess([], returncode, 'LoadState='+loaded+'\nCPUWeight='+weight+'\n', '')
        with patch.object(thermal_control.subprocess, 'run', return_value=result):
            return thermal_control.cpu_controller_settings('bird-atlas-recorder@test.service')

    def test_explicit_default_enables_controller_without_setting_a_quota(self):
        for value in ('', '[not set]', 'infinity', '18446744073709551615'):
            text = self.settings(value)
            self.assertIn('CPUWeight=100\n', text)
            self.assertNotIn('CPUQuota', text)
        self.assertIn('CPUWeight=100\n', self.settings('', loaded='not-found', returncode=1))

    def test_existing_weights_and_idle_policy_are_preserved(self):
        self.assertIn('CPUWeight=1200\n', self.settings('1200'))
        for value in ('0', 'idle'):
            self.assertIn('CPUWeight=idle\n', self.settings(value))
        for value in ('-1','10001','bad'):
            with self.assertRaises(ValueError):self.settings(value)

    def test_manager_failure_does_not_silently_replace_existing_policy(self):
        with self.assertRaises(RuntimeError):self.settings('', returncode=1)
        with self.assertRaises(RuntimeError):self.settings('', loaded='')


class InstallerRollbackTests(unittest.TestCase):
    def test_failed_service_activation_restores_exact_files_and_service_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, installed, systemd = root/'source', root/'installed', root/'systemd'
            source.mkdir(); installed.mkdir(); systemd.mkdir()
            for name in (*thermal_control.FILES, thermal_control.UNIT):
                (source/name).write_text('new '+name+'\n')
            originals = {installed/'thermal_control.py': b'working controller\n',
                         systemd/thermal_control.UNIT: b'working service\n',
                         systemd/'bird-atlas-recorder@test.service.d/85-thermal-accounting.conf':
                             b'[Service]\nCPUAccounting=yes\nCPUWeight=1200\n'}
            for path, value in originals.items():
                path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(value)
            calls=[]
            def systemctl(args, **kwargs):
                calls.append(args)
                if args[1] == 'show':
                    return subprocess.CompletedProcess(args,0,'LoadState=loaded\nCPUWeight=1200\n','')
                if args[1:3] == ['enable','--now']:
                    raise subprocess.CalledProcessError(1,args)
                return subprocess.CompletedProcess(args,0,'','')
            with patch.object(thermal_control, 'INSTALL', installed), patch.object(thermal_control, 'SYSTEMD', systemd), \
                    patch.object(thermal_control.os, 'geteuid', return_value=0), \
                    patch.object(thermal_control.pwd, 'getpwnam'), \
                    patch.object(thermal_control.subprocess, 'run', side_effect=systemctl):
                with self.assertRaises(subprocess.CalledProcessError):
                    thermal_control.install(source, root/'backup', 'test')
            for path,value in originals.items():self.assertEqual(path.read_bytes(),value)
            for name in thermal_control.FILES[1:]:self.assertFalse((installed/name).exists())
            self.assertIn(['systemctl','enable','bird-atlas-thermal@test.service'],calls)
            self.assertIn(['systemctl','start','bird-atlas-thermal@test.service'],calls)


class OwnedQuotaTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.unit='bird-atlas-recorder@test.service'
        self.path=self.root/'system.slice'/self.unit/'cpu.max'
        self.path.parent.mkdir(parents=True);self.path.write_text('max 100000\n')
        self.marker=self.root/'runtime/owned.json'
        self.controller=thermal_control.Controller(self.unit,self.marker,root=self.root,boot=lambda:'boot',cores=4)
        self.preferences={'enabled':True,'target_c':65}

    def tick(self,temp=70,embedded=True,enabled=True):
        return self.controller.tick(embedded=embedded,preferences={**self.preferences,'enabled':enabled},path=self.path,temperature=temp)

    def test_hot_recognition_is_limited_and_standard_mode_restores_exact_allowance(self):
        state=self.tick()
        self.assertTrue(state['limiting']);self.assertEqual(self.path.read_text().strip(),'350000 100000')
        self.tick();self.assertEqual(self.path.read_text().strip(),'300000 100000')
        state=self.tick(embedded=False)
        self.assertFalse(state['limiting']);self.assertEqual(self.path.read_text().strip(),'max 100000')
        self.assertFalse(self.marker.exists())
        self.tick(temp=100,embedded=False)
        self.assertEqual(self.path.read_text().strip(),'max 100000')

    def test_disabling_and_cooling_restore_the_preexisting_quota_without_raising_it(self):
        self.path.write_text('250000 100000\n')
        self.tick();self.assertEqual(self.path.read_text().strip(),'200000 100000')
        self.tick(enabled=False);self.assertEqual(self.path.read_text().strip(),'250000 100000')
        self.tick();self.tick(temp=60);self.tick(temp=60);self.tick(temp=60)
        self.assertEqual(self.path.read_text().strip(),'250000 100000')
        self.assertFalse(self.marker.exists())

    def test_hot_controller_keeps_capture_floor_and_does_not_raise_lower_external_cap(self):
        for _ in range(20):status=self.tick(temp=100)
        self.assertEqual(self.path.read_text().strip(),'200000 100000')
        self.assertTrue(status['at_capture_floor'])
        self.controller.release()
        for allowance in ('50000 100000','150000 100000','200000 100000'):
            self.path.write_text(allowance+'\n')
            status=self.tick(temp=100)
            self.assertEqual(self.path.read_text().strip(),allowance)
            self.assertFalse(status['limiting'])
            self.assertTrue(status['at_capture_floor'])
            self.assertFalse(self.marker.exists())

    def test_cooling_from_the_measured_floor_recovers_the_original_unlimited_allowance(self):
        for _ in range(20):self.tick(temp=100)
        self.assertEqual(self.path.read_text().strip(),'200000 100000')
        for _ in range(10):self.tick(temp=60)
        self.assertEqual(self.path.read_text().strip(),'max 100000')
        self.assertFalse(self.marker.exists())

    def test_fewer_than_two_cores_bounds_the_floor_without_inventing_capacity(self):
        self.controller=thermal_control.Controller(self.unit,self.marker,root=self.root,boot=lambda:'boot',cores=1)
        for _ in range(20):status=self.tick(temp=100)
        self.assertEqual(self.path.read_text().strip(),'max 100000')
        self.assertFalse(status['limiting']);self.assertTrue(status['at_capture_floor'])
        self.assertFalse(self.marker.exists())
        self.path.write_text('50000 100000\n')
        self.tick(temp=100)
        self.assertEqual(self.path.read_text().strip(),'50000 100000')
        self.assertFalse(self.marker.exists())

    def test_external_cpu_changes_are_preserved_during_operation_and_cleanup(self):
        self.tick();self.path.write_text('12000 100000\n')
        state=self.tick()
        self.assertEqual(state['state'],'Existing CPU allowance preserved')
        self.tick();self.controller.release()
        self.assertEqual(self.path.read_text().strip(),'12000 100000')

    def test_controller_restart_and_unacknowledged_write_restore_original(self):
        self.tick()
        restarted=thermal_control.Controller(self.unit,self.marker,root=self.root,boot=lambda:'boot',cores=4)
        restarted.release();self.assertEqual(self.path.read_text().strip(),'max 100000')
        self.controller=restarted
        self.tick()
        owned=json.loads(self.marker.read_text());owned['pending']='20000 100000'
        self.marker.write_text(json.dumps(owned));self.path.write_text('20000 100000\n')
        restarted=thermal_control.Controller(self.unit,self.marker,root=self.root,boot=lambda:'boot',cores=4)
        restarted.release();self.assertEqual(self.path.read_text().strip(),'max 100000')

    def test_recorder_cgroup_replacement_and_reboot_do_not_restore_stale_limits(self):
        self.tick()
        replacement=self.path.with_name('replacement');replacement.write_text('90000 100000\n');replacement.replace(self.path)
        self.controller.release();self.assertEqual(self.path.read_text().strip(),'90000 100000')
        self.path.write_text('300000 100000\n');self.tick()
        restarted=thermal_control.Controller(self.unit,self.marker,root=self.root,boot=lambda:'new-boot',cores=4)
        restarted.release();self.assertNotEqual(self.path.read_text().strip(),'300000 100000')

    def test_invalid_sensor_releases_owned_limit_and_path_cannot_escape_recorder(self):
        self.tick()
        with self.assertRaises(ValueError):self.tick(temp=math.nan)
        self.assertEqual(self.path.read_text().strip(),'max 100000')
        with self.assertRaises(ValueError):
            self.controller.tick(embedded=True,preferences=self.preferences,path=self.root/'cpu.max',temperature=70)

    def test_missing_recorder_cgroup_clears_owned_state(self):
        self.tick();self.path.unlink()
        state=self.controller.tick(embedded=True,preferences=self.preferences,path=None,temperature=70)
        self.assertEqual(state['state'],'Waiting for recognition')
        self.assertFalse(self.marker.exists())

    def test_capability_failure_releases_only_owned_quota(self):
        self.tick()
        unavailable={'state':'Temperature control unavailable','reason':'cpu_controller_not_enabled'}
        state=self.controller.tick(embedded=True,preferences=self.preferences,path=None,temperature=50,unavailable=unavailable)
        self.assertFalse(state['available']);self.assertFalse(self.marker.exists())
        self.assertEqual(self.path.read_text().strip(),'max 100000')


if __name__=='__main__':unittest.main()
