from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import memory_policy as policy


class MemoryPolicyTest(unittest.TestCase):
    def fixture(self, work):
        root = Path(work) / 'pi'
        (root / 'etc/rpi').mkdir(parents=True)
        (root / 'etc/rpi/swap.conf').write_text('[Main]\n#Mechanism=auto\n')
        (root / 'var').mkdir()
        return root

    def test_stages_and_restores_without_touching_active_swap(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            swap = root / policy.SWAP
            swap.write_bytes(b'active swap backing file must stay intact')
            config = root / policy.CONFIG
            config.parent.mkdir()
            before = b'[Main]\nMechanism=zram+file\n'
            config.write_bytes(before)
            config.chmod(0o640)
            backup = Path(work) / 'before'
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 4 * 1024**3})()):
                result = policy.install(root, backup)
            self.assertTrue(result['changed'])
            self.assertTrue(result['requires_reboot'])
            self.assertFalse(result['active_swap_changed'])
            self.assertEqual(config.read_bytes(), policy.CONTENT)
            self.assertEqual(config.stat().st_mode & 0o777, 0o644)
            self.assertEqual(swap.read_bytes(), b'active swap backing file must stay intact')
            self.assertEqual((backup / 'previous.json').stat().st_mode & 0o777, 0o600)
            restored = policy.restore(backup)
            self.assertTrue(restored['requires_reboot'])
            self.assertEqual(config.read_bytes(), before)
            self.assertEqual(config.stat().st_mode & 0o777, 0o640)

    def test_new_policy_removal_on_rollback(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 4 * 1024**3})()):
                policy.install(root, Path(work) / 'before')
            policy.restore(Path(work) / 'before')
            self.assertFalse((root / policy.CONFIG).exists())

    def test_reuses_existing_swap_size_for_capacity_check(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            with (root / policy.SWAP).open('wb') as swap:
                swap.truncate(policy.SWAP_MIB * policy.MIB)
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': policy.MIB * 1024})()):
                self.assertEqual(policy.plan(root)['reusable_swap_file_bytes'], 2 * 1024**3)

    def test_insufficient_storage_does_not_create_backup_or_config(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            backup = Path(work) / 'before'
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': policy.MIB})()):
                with self.assertRaisesRegex(ValueError, 'Insufficient disk space'):
                    policy.install(root, backup)
            self.assertFalse(backup.exists())
            self.assertFalse((root / policy.CONFIG).exists())

    def test_refuses_symlink_parent(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            other = Path(work) / 'other'
            other.mkdir()
            (root / 'etc/rpi/swap.conf.d').symlink_to(other)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                policy.plan(root)
            self.assertEqual(list(other.iterdir()), [])

    def test_refuses_later_conflicting_override(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            later = root / 'etc/rpi/swap.conf.d/99-local.conf'
            later.parent.mkdir()
            later.write_text('[Main]\nMechanism=zram\n')
            with self.assertRaisesRegex(ValueError, 'later rpi-swap drop-in'):
                policy.plan(root)

    def test_refuses_independently_managed_swap(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            (root / 'etc/fstab').write_text('/var/swap none swap sw 0 0\n')
            with self.assertRaisesRegex(ValueError, 'independently managed by fstab'):
                policy.plan(root)
            (root / 'etc/fstab').unlink()
            (root / 'proc').mkdir()
            (root / 'proc/swaps').write_text('Filename Type Size Used Priority\n/var/swap file 2097148 32 -2\n')
            with self.assertRaisesRegex(ValueError, 'not proven to be managed by rpi-swap'):
                policy.plan(root)
            generated = root / 'run/systemd/generator/var-swap.swap'
            generated.parent.mkdir(parents=True)
            generated.write_text('[Unit]\nDescription=rpi-swap managed swap device (swapfile)\n')
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 4 * 1024**3})()):
                self.assertTrue(policy.plan(root)['requires_reboot'])

    def test_preserves_verified_legacy_disk_swap(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            (root / 'etc/rpi/swap.conf').unlink()
            (root / 'etc/dphys-swapfile').write_text('CONF_SWAPSIZE=2048\nCONF_MAXSWAP=4096\n')
            enabled = root / 'etc/systemd/system/multi-user.target.wants/dphys-swapfile.service'
            enabled.parent.mkdir(parents=True)
            enabled.touch()
            (root / 'proc').mkdir()
            (root / 'proc/swaps').write_text('Filename Type Size Used Priority\n/var/swap file 2097148 32 -2\n')
            with (root / policy.SWAP).open('wb') as swap:
                swap.truncate(policy.SWAP_MIB * policy.MIB)
            before = (root / 'etc/dphys-swapfile').read_bytes()
            result = policy.install(root, Path(work) / 'before')
            self.assertEqual(result['mode'], 'legacy_disk_swap_preserved')
            self.assertFalse(result['changed'])
            self.assertFalse(result['requires_reboot'])
            self.assertFalse((root / policy.CONFIG).exists())
            self.assertEqual((root / 'etc/dphys-swapfile').read_bytes(), before)
            self.assertFalse(policy.restore(Path(work) / 'before')['active_swap_changed'])

    def test_rejects_unverified_legacy_swap(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            (root / 'etc/rpi/swap.conf').unlink()
            with self.assertRaisesRegex(ValueError, 'verified persistent'):
                policy.plan(root)

    def test_rollback_preserves_subsequent_administrator_change(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            backup = Path(work) / 'before'
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 4 * 1024**3})()):
                policy.install(root, backup)
            config = root / policy.CONFIG
            config.write_text('subsequent administrator change\n')
            with self.assertRaisesRegex(ValueError, 'changed after installation'):
                policy.restore(backup)
            self.assertEqual(config.read_text(), 'subsequent administrator change\n')

    def test_rollback_checks_backup_contents(self):
        with tempfile.TemporaryDirectory() as work:
            root = self.fixture(work)
            config = root / policy.CONFIG
            config.parent.mkdir()
            config.write_text('[Main]\nMechanism=zram\n')
            backup = Path(work) / 'before'
            with patch.object(policy.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 4 * 1024**3})()):
                policy.install(root, backup)
            (backup / 'previous.conf').write_text('damaged backup')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                policy.restore(backup)
            self.assertEqual(config.read_bytes(), policy.CONTENT)


if __name__ == '__main__':
    unittest.main()
