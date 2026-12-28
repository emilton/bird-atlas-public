"""Exercise real ALSA listing/sysfs shapes and microphone attachment policy."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import auto_capture as capture
from portal_priority import Priority


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sound = self.root / 'sound'
        self.devices = self.root / 'dev'
        self.devices.mkdir()
        self.rows = []

    def add(self, index, card, name, *, usb=False, device=0, capture_node=True):
        self.rows.append(f'card {index}: {card} [{name}], device {device}: USB Audio [USB Audio]')
        location = self.root / ('hardware' + str(index)) / 'interface'
        location.mkdir(parents=True)
        node = self.sound / ('card' + str(index))
        node.mkdir(parents=True)
        (node / 'device').symlink_to(location)
        if usb:
            for filename, value in [('idVendor', '0d8c'), ('idProduct', '0014')]:
                (location.parent / filename).write_text(value)
        if capture_node:
            (self.devices / f'pcmC{index}D{device}c').touch()

    def discover(self):
        return capture.discover('\n'.join(self.rows), sound=self.sound, devices=self.devices)

    def test_usb_is_selected_after_card_index_changes(self):
        self.add(4, 'Device', 'USB Audio Device', usb=True)
        selected = self.discover()
        self.assertEqual((selected.index, selected.card, selected.kind), (4, 'Device', 'usb'))
        self.assertEqual(selected.name, 'USB Audio Device, USB Audio')
        self.assertEqual(selected.identity, 'usb-id:0d8c:0014:')
        self.assertEqual(selected.source()['samplerate'], 48000)
        self.assertEqual(selected.source()['device'], ':4,0')

    def test_codec_zero_has_priority_even_with_a_usb_microphone(self):
        self.add(2, 'Zero_1', 'RPi Codec Zero')
        self.add(0, 'Device', 'USB Audio Device', usb=True)
        self.assertEqual(self.discover().card, 'Zero_1')
        self.assertEqual(self.discover().name, 'RPi Codec Zero')

    def test_recreated_capture_node_is_a_new_input_even_at_the_same_port(self):
        self.add(0, 'Device', 'USB Audio Device', usb=True)
        before = self.discover()
        node = self.devices / 'pcmC0D0c'
        node.rename(self.devices / 'removed-capture-node')
        node.touch()
        after = self.discover()
        self.assertEqual(before.identity, after.identity)
        self.assertEqual(before.index, after.index)
        self.assertNotEqual(before, after, 'reattachment must refresh a stale capture pipeline')

    def test_playback_only_hardware_cannot_be_selected(self):
        self.add(0, 'Speaker', 'USB Speaker', usb=True, capture_node=False)
        with self.assertRaisesRegex(ValueError, 'No supported microphone'):
            self.discover()

    def test_multiple_usb_mics_use_consistent_port_order_without_prompting(self):
        self.add(0, 'Device', 'USB Audio Device', usb=True)
        self.add(1, 'Device_1', 'USB Audio Device', usb=True)
        self.assertEqual(self.discover().card, 'Device')
        self.rows.reverse()
        self.assertEqual(self.discover().card, 'Device')

    def test_saved_selection_overrides_codec_priority_and_never_silently_changes_to_a_different_input(self):
        self.add(2, 'Zero_1', 'RPi Codec Zero')
        self.add(0, 'Device', 'USB Audio Device', usb=True)
        choices = capture.available('\n'.join(self.rows), sound=self.sound, devices=self.devices)
        usb = next(c for c in choices if c.kind == 'usb')
        with patch.object(capture, 'selection', return_value=usb.id):
            self.assertEqual(self.discover().card, 'Device')
            (self.devices / 'pcmC0D0c').unlink()
            with self.assertRaisesRegex(ValueError, 'selected microphone is disconnected'):
                self.discover()
        self.assertEqual(self.discover().kind, 'codec')


class HotplugTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        self.marker = self.runtime / 'bird-atlas-portal-priority-test/owned.json'

    def refresh(self, state, *, paused=False, enabled='enabled', present=True, capturing=False,
                result='exec-condition'):
        snapshot = (f'UnitFileState={enabled}\nActiveState={state}\nResult={result}\n'
                    'InactiveEnterTimestampMonotonic=100\n')
        with patch.object(capture.os, 'geteuid', return_value=0), \
             patch.object(capture, 'RUNTIME', self.runtime), \
             patch.object(capture.pwd, 'getpwnam', return_value=SimpleNamespace(pw_dir='/home/test', pw_uid=1000)), \
             patch.object(capture, 'discover', side_effect=None if present else ValueError('absent')), \
             patch.object(capture, 'portal_paused', return_value=paused), \
             patch.object(capture, 'already_capturing', return_value=capturing), \
             patch.object(capture.subprocess, 'run', return_value=SimpleNamespace(stdout=snapshot)) as commands:
            capture.refresh('test')
        return [call.args[0] for call in commands.call_args_list]

    def test_plugging_a_mic_starts_an_enabled_waiting_recorder(self):
        self.assertIn(['systemctl', '--no-block', 'start', 'bird-atlas-recorder@test.service'], self.refresh('inactive'))

    def test_replacement_reconfigures_a_running_recorder(self):
        self.assertIn(['systemctl', '--no-block', 'restart', 'bird-atlas-recorder@test.service'], self.refresh('active'))

    def test_adding_a_nonpreferred_input_does_not_interrupt_current_capture(self):
        self.assertEqual(len(self.refresh('active', capturing=True)), 1)

    def test_attachment_respects_portal_pause_disabled_station_and_ongoing_start(self):
        for values in [dict(paused=True), dict(enabled='disabled'), dict(present=False)]:
            self.assertEqual(len(self.refresh('inactive', **values)), 1)
        self.assertEqual(len(self.refresh('activating')), 1)

    def test_operator_stopped_recorder_is_not_restarted_or_queued(self):
        for paused in (False, True):
            self.assertEqual(len(self.refresh('inactive', paused=paused, result='success')), 1)
        self.assertFalse(self.marker.with_name('pending-capture').exists())

    def test_waiting_recorder_starts_once_after_portal_pause_even_after_controller_restart(self):
        recorder = Mock()
        recorder.snapshot.return_value = dict(ActiveState='inactive', UnitFileState='enabled',
                                               Result='exec-condition', InactiveEnterTimestampMonotonic='100')
        controller = Priority(recorder, self.marker)
        controller.tick(True)
        self.refresh('inactive', paused=True)
        controller.tick(True)
        recorder.start.assert_not_called()
        controller = Priority(recorder, self.marker)
        controller.tick(False)
        controller.tick(False)
        recorder.start.assert_called_once_with()
        self.assertFalse(controller.pending.exists())

    def test_deferred_attachment_does_not_undo_later_changes(self):
        for changes in (dict(ActiveState='active'), dict(UnitFileState='disabled'),
                        dict(Result='success'), dict(InactiveEnterTimestampMonotonic='101')):
            with self.subTest(changes=changes):
                recorder = Mock()
                state = dict(ActiveState='inactive', UnitFileState='enabled', Result='exec-condition',
                             InactiveEnterTimestampMonotonic='100')
                recorder.snapshot.return_value = {**state, **changes}
                self.refresh('inactive', paused=True)
                controller = Priority(recorder, self.marker)
                controller.tick(False)
                recorder.start.assert_not_called()
                self.assertFalse(controller.pending.exists())

    def test_transient_status_error_keeps_deferred_event_for_next_poll(self):
        recorder = Mock()
        recorder.snapshot.side_effect = [OSError('systemd unavailable'),
            dict(ActiveState='inactive', UnitFileState='enabled', Result='exec-condition',
                 InactiveEnterTimestampMonotonic='100')]
        self.refresh('inactive', paused=True)
        controller = Priority(recorder, self.marker)
        with self.assertRaises(OSError):
            controller.tick(False)
        self.assertTrue(controller.pending.exists())
        controller.tick(False)
        recorder.start.assert_called_once_with()
        self.assertFalse(controller.pending.exists())


if __name__ == '__main__':
    unittest.main()
