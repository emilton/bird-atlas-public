import unittest

from recovery import Recovery


class RecoveryTests(unittest.TestCase):
    def test_saved_network_cannot_interrupt_an_active_hotspot(self):
        recovery = Recovery(0, True)
        self.assertIsNone(recovery.action(10, 'home'))
        self.assertIsNone(recovery.action(44, 'waiting'))
        self.assertEqual(recovery.action(45, 'waiting'), 'hotspot')
        for now in (46, 91, 161, 3600, 86400):
            self.assertIsNone(recovery.action(now, 'hotspot'))

    def test_fresh_station_remains_a_hotspot_indefinitely(self):
        recovery = Recovery(0, False)
        self.assertIsNone(recovery.action(7, 'waiting'))
        self.assertEqual(recovery.action(8, 'waiting'), 'hotspot')
        for now in (9, 60, 3600, 86400):
            self.assertIsNone(recovery.action(now, 'hotspot'))

    def test_manual_join_has_priority_over_automatic_recovery(self):
        recovery = Recovery(0, True)
        recovery.action(1, 'hotspot')
        self.assertIsNone(recovery.action(100, 'hotspot', pending=True))
        self.assertIsNone(recovery.action(101, 'waiting', pending=True))
        recovery.defer(120)
        self.assertIsNone(recovery.action(121, 'hotspot'))
        self.assertIsNone(recovery.action(166, 'hotspot'))

    def test_radio_can_disappear_again_after_home_recovery(self):
        recovery = Recovery(0, True)
        recovery.action(50, 'home')
        self.assertEqual(recovery.action(85, 'waiting'), 'hotspot')
        recovery.action(86, 'hotspot')
        self.assertIsNone(recovery.action(131, 'hotspot'))
        self.assertEqual(recovery.action(132, 'waiting'), 'hotspot')


if __name__ == '__main__':
    unittest.main()
