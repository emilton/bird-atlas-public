"""Verify release retention and rollback without changing station services."""
from contextlib import contextmanager
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location("pi_site_install", Path(__file__).with_name("install.py"))
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallTests(unittest.TestCase):
    def exercise(self, healthy, wifi_only=False, stale_path="/birds/atlas/index.html"):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            base = home / "releases"
            for name in ("previous", "obsolete"):
                (base / name / "site").mkdir(parents=True)
                (base / name / "server.py").write_text("old")
            (base / "current").symlink_to(base / "previous")
            kit = home / "birdnet-pi-test"
            kit.mkdir()
            (kit / "detector_settings.py").touch()
            drop = home / "settings.conf"
            drop.write_text(installer.CONFIG)
            bundle = home / "new.pyz"
            with ZipFile(bundle, "w") as archive:
                archive.writestr("server.py", "new")
                archive.writestr("platform-build.json", '{"id":"shared-platform"}')
                archive.writestr("portal_priority.py", "new")
                archive.writestr("portal_presence.py", "new")
                for name in ("live_audio.py", "auto_capture.py", "thermal_settings.py", "thermal_control.py", "bird-atlas-thermal@.service"):
                    archive.writestr(name, "new")
                archive.writestr("bird-atlas-portal-priority@.service", "new")
                archive.writestr("site/atlas/index.html", "<html>new</html>")
            release = base / sha256(bundle.read_bytes()).hexdigest()[:16]
            @contextmanager
            def response(url, **kwargs):
                self.assertTrue(url.startswith('http://192.0.2.12/' if wifi_only else 'http://127.0.0.1:8765/'))
                class Reply:
                    headers = {"ETag": '"' + (release.name if healthy or not url.endswith(stale_path) else "wrong") + '-1"'}
                    def read(self):
                        if url.endswith("/api/activity/display"):
                            return json.dumps({"hours": [0] * 24, "recent": []}).encode()
                        return b'{"source":"station","state":"waiting"}'
                yield Reply()
            with patch.object(installer, "BASE", base), patch.object(installer, "DROP", drop), \
                 patch.object(installer, "health_origin", return_value='http://192.0.2.12' if wifi_only else 'http://127.0.0.1:8765'), \
                 patch.object(Path, "home", return_value=home), \
                 patch.object(installer.subprocess, "check_output", return_value="loaded"), \
                 patch.object(installer, "reload_service"), patch.object(installer, "urlopen", response), \
                 patch.object(installer.time, "sleep"), \
                 patch.object(installer, "native_priority", return_value=base/'native-backup') as native, \
                 patch.object(installer, "restore_native_priority") as restore_native, \
                 patch.object(installer, "native_thermal", return_value=base/'thermal-backup') as thermal, \
                 patch.object(installer, "restore_native_thermal") as restore_thermal:
                if healthy:
                    installer.install(bundle)
                    self.assertEqual((base / "current").resolve(), release)
                    self.assertEqual(json.loads((release / 'platform-build.json').read_text())['id'], 'shared-platform')
                    self.assertTrue((base / "previous").is_dir())
                    self.assertFalse((base / "obsolete").exists())
                    metadata = json.loads(next(base.glob("backups/*/previous.json")).read_text())
                    self.assertTrue(metadata["verified"])
                    native.assert_called_once()
                    thermal.assert_called_once()
                    self.assertEqual(metadata['native_thermal'], str(base/'thermal-backup'))
                    restore_native.assert_not_called()
                    restore_thermal.assert_not_called()
                else:
                    with self.assertRaisesRegex(RuntimeError, "did not serve"):
                        installer.install(bundle)
                    self.assertEqual((base / "current").resolve(), base / "previous")
                    self.assertTrue((base / "obsolete").exists())
                    restore_native.assert_called_once_with(release, base/'native-backup')
                    restore_thermal.assert_called_once_with(release, base/'thermal-backup')

    def test_verified_deployment_keeps_previous_release(self):
        self.exercise(True)

    def test_failed_deployment_restores_previous_before_cleanup(self):
        self.exercise(False)

    def test_stale_display_rolls_back_before_retention(self):
        self.exercise(False, wifi_only=True, stale_path="/display")

    def test_wifi_only_deployment_keeps_retention_and_rollback(self):
        self.exercise(True, wifi_only=True)
        self.exercise(False, wifi_only=True)

    def test_wifi_only_health_uses_the_wlan_address(self):
        addresses = '[{"addr_info":[{"family":"inet","scope":"global","local":"192.0.2.12"}]}]'
        with patch.object(installer, 'usb_web_enabled', return_value=False), \
             patch.object(installer.subprocess, 'check_output', return_value=addresses):
            self.assertEqual(installer.health_origin(), 'http://192.0.2.12')

    def test_reload_keeps_an_explicitly_disabled_usb_worker_stopped(self):
        with patch.object(installer, 'usb_web_enabled', return_value=False), \
             patch.object(Path, 'is_file', return_value=False), \
             patch.object(installer.subprocess, 'run') as run:
            installer.reload_service()
            calls = [args.args[0] for args in run.call_args_list]
            self.assertIn(['systemctl', '--user', 'stop', installer.SERVICE], calls)
            self.assertNotIn(['systemctl', '--user', 'restart', installer.SERVICE], calls)

    def test_reload_refreshes_an_installed_wlan_wrapper_and_skips_an_absent_one(self):
        for installed in (True, False):
            with self.subTest(installed=installed), \
                 patch.object(Path, 'is_file', return_value=True), \
                 patch.object(Path, 'read_bytes', return_value=b'Raspberry Pi Zero 2 W'), \
                 patch('pwd.getpwuid') as account, \
                 patch.object(installer.subprocess, 'check_output', return_value='loaded' if installed else 'not-found'), \
                 patch.object(installer.subprocess, 'run') as run:
                account.return_value.pw_name = 'birdnet'
                installer.reload_service()
                calls = [args.args[0] for args in run.call_args_list]
                self.assertIn(['systemctl', '--user', 'restart', installer.SERVICE], calls)
                self.assertEqual(['sudo', '-n', 'systemctl', 'try-restart',
                                  'bird-atlas-wlan@birdnet.service'] in calls, installed)

    def test_reload_refreshes_an_existing_online_worker_without_starting_an_unconfigured_one(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(Path, 'home', return_value=Path(temp)), \
             patch.object(installer, 'usb_web_enabled', return_value=False), \
             patch.object(installer.subprocess, 'run') as run:
            installer.reload_service()
            online = ['systemctl', '--user', 'try-restart', 'bird-atlas-online.service']
            self.assertNotIn(online, [call.args[0] for call in run.call_args_list])
            unit = Path(temp) / '.config/systemd/user/bird-atlas-online.service'
            unit.parent.mkdir(parents=True)
            unit.touch()
            installer.reload_service()
            run.assert_any_call(online, check=True)


if __name__ == "__main__":
    unittest.main()
