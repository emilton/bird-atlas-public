"""A changed Pi network/control runtime must identify a different shared release."""
from pathlib import Path
import copy
import json
import shutil
import tempfile
import unittest

from platform_release import ROOT, manifest


class PlatformReleaseTests(unittest.TestCase):
    def test_pi_runtime_changes_update_identity_without_changing_the_engine_pin(self):
        current = manifest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in current['components']:
                destination = root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, destination)
            for name in ('web', 'oled'):
                (root / 'bird-emoji' / name).mkdir(exist_ok=True)
            baseline = manifest(root)
            for name in ('station-lab/pi-kit/wifi/manager.py',
                         'station-lab/pi-kit/wifi/recovery.py',
                         'station-lab/pi-kit/wifi/bird-atlas-wlan@.service',
                         'station-lab/pi-kit/peripherals/bird-atlas-recorder@.service'):
                with self.subTest(runtime=name):
                    path = root / name
                    original = path.read_bytes()
                    path.write_bytes(original + b'\n# changed runtime revision\n')
                    changed = manifest(root)
                    self.assertNotEqual(changed['id'], baseline['id'])
                    self.assertEqual(changed['inference'], baseline['inference'])
                    path.write_bytes(original)


    def test_pi_manifest_uses_selected_build_without_relabeling_container(self):
        global_container = ROOT / 'station-container/engine.json'
        original = global_container.read_bytes()
        current = manifest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in current['components']:
                destination = root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, destination)
            for name in ('web', 'oled'):
                (root / 'bird-emoji' / name).mkdir(exist_ok=True)
            container = root / 'station-container/engine.json'
            controlled = json.loads(container.read_text())
            controlled['source'] = {'commit': '2185590c83cb21811d57efcdd1ac11d81acc6244',
                                    'dirty': True,
                                    'changes_sha256': '1' * 64}
            container.write_text(json.dumps(controlled))
            default = manifest(root)
            selected = {
                'source': {'commit': '2185590c83cb21811d57efcdd1ac11d81acc6244', 'dirty': True,
                           'changes_sha256': '2' * 64},
                'target': 'linux-arm64', 'go': '1.27.4', 'build_tags': 'noembed,skipfrontend,notflite',
                'onnxruntime': '1.32.0', 'api_listener': '127.0.0.1',
                'replay_sha256': '3' * 64,
                'hour_sweep_sha256': '4' * 64,
                'binaries': {'birdnet-go': '5' * 64,
                             'replay.test': '6' * 64},
            }
            frozen = copy.deepcopy(selected)
            native = manifest(root, native_build=selected)
            self.assertEqual(default['inference'], controlled['source'])
            self.assertEqual(native['inference'], frozen['source'])
            self.assertEqual(native['nativeBuild'], frozen)
            self.assertNotEqual(native['id'], default['id'])
            self.assertEqual(json.loads(container.read_text()), controlled)
            self.assertEqual(manifest(root), default)
            selected['binaries']['birdnet-go'] = 'later mutation'
            self.assertEqual(native['nativeBuild'], frozen)
        self.assertEqual(global_container.read_bytes(), original)
        self.assertEqual(manifest(), current)


if __name__ == '__main__':
    unittest.main()
