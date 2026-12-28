"""Exercise home reset and supervision without real devices, settings or sockets."""
from contextlib import closing, ExitStack
from email.message import Message
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[1] / "station-lab/pi-kit")]
import inputs
import matches
import retain
try:
    import yaml
except ImportError:
    yaml = None
spec = importlib.util.spec_from_file_location("recorder_reliability_server", HERE / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

USB = "a" * 16
CONFIG = {"primary": {"name": "Camera", "enabled": True}, USB: {"name": "USB", "enabled": True}}


class RecorderTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        for module in (server, inputs, matches):
            stack.enter_context(patch.object(module, "BASE", self.base))
        workers = {}
        for module in (server, inputs):
            stack.enter_context(patch.object(module, "workers", workers))
        stack.enter_context(patch.object(server, "root_for", side_effect=self.root))
        inputs.save(CONFIG)

    def root(self, ident):
        return self.base / ident / "data"

    def fixture(self, ident):
        root = self.root(ident)
        (root / "clips").mkdir(parents=True)
        (root / "clips/bird.wav").write_bytes(b"recording")
        with closing(sqlite3.connect(matches.database(root))) as db:
            db.executescript("""
                CREATE TABLE labels(id); INSERT INTO labels VALUES(1);
                CREATE TABLE schema_migrations(id); INSERT INTO schema_migrations VALUES(1);
                CREATE TABLE detections(id); INSERT INTO detections VALUES(1);
                CREATE TABLE atlas_match_members(id); INSERT INTO atlas_match_members VALUES(1);
                CREATE TABLE atlas_match_progress(id); INSERT INTO atlas_match_progress VALUES(1);
            """)

    def counts(self, ident):
        with closing(matches.connect(matches.database(self.root(ident)), "ro")) as db:
            return [db.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in
                    ("labels", "schema_migrations", "detections", "atlas_match_members", "atlas_match_progress")]

    def reset(self):
        body = b'{"confirm":"reset"}'
        headers = Message()
        headers["X-Atlas-Owner"] = "1"
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
        request = Mock(path=server.PREFIX_URL + "/reset", headers=headers, rfile=BytesIO(body))
        with patch.object(server.detector_settings, "password_authorization", return_value=None), \
                patch("station_reset.preferences", return_value={"reset": True}), patch.object(server, "BROWSING"), \
                patch.object(server, "wake"):
            server.Handler.do_POST(request)
        return request.json.call_args.args[0]

    def test_home_reset_preserves_catalogs_and_migrations_on_both_inputs(self):
        for ident in CONFIG:
            self.fixture(ident)
        (self.base / ".match-store").write_text(USB)
        self.assertEqual(self.reset(), 200)
        for ident in CONFIG:
            self.assertEqual(self.counts(ident), [1, 1, 0, 0, 0])
            self.assertFalse((self.root(ident) / "clips/bird.wav").exists())
        self.assertIsNone(matches.store_path())
        self.assertEqual(list(inputs.load()), ["primary"])

    def test_home_reset_clears_only_matches_on_retired_owner(self):
        retired = "b" * 16
        for ident in (*CONFIG, retired):
            self.fixture(ident)
        (self.base / ".match-store").write_text(retired)
        self.assertEqual(self.reset(), 200)
        self.assertEqual(self.counts(retired), [1, 1, 1, 0, 0])
        self.assertTrue((self.root(retired) / "clips/bird.wav").exists())
        self.assertIsNone(matches.store_path())

    def test_bad_secondary_storage_prevents_deletion_on_first_input(self):
        self.fixture("primary")
        self.root(USB).mkdir(parents=True)
        (self.root(USB) / "clips").write_text("not a directory")
        self.assertEqual(self.reset(), 503)
        self.assertEqual(self.counts("primary"), [1, 1, 1, 1, 1])
        self.assertTrue((self.root("primary") / "clips/bird.wav").is_file())
        self.assertEqual(inputs.load(), CONFIG)

    def test_bad_secondary_database_prevents_deletion_on_first_input(self):
        self.fixture("primary")
        self.root(USB).mkdir(parents=True)
        matches.database(self.root(USB)).write_bytes(b"invalid database" * 100)
        self.assertEqual(self.reset(), 503)
        self.assertEqual(self.counts("primary"), [1, 1, 1, 1, 1])
        self.assertTrue((self.root("primary") / "clips/bird.wav").is_file())
        self.assertEqual(inputs.load(), CONFIG)

    def test_invalid_config_cannot_replace_saved_settings_or_trigger_retention(self):
        for invalid in (None, [], {}, {**CONFIG, USB: None}, {**CONFIG, USB: {"name": "USB"}},
                        {**CONFIG, USB: {"name": 1, "enabled": False}},
                        {**CONFIG, USB: {"name": "USB", "enabled": "false"}},
                        {**CONFIG, "../outside": CONFIG[USB]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                inputs.save(invalid)
        self.assertEqual(inputs.load(), CONFIG)
        (self.base / "stations.json").write_text(json.dumps({**CONFIG, USB: {"name": "USB"}}))
        with patch.object(retain, "root_for") as root, patch.object(retain, "expire_calls") as expire:
            retain.sweep()
            root.assert_not_called()
            expire.assert_not_called()

    def test_maintenance_retries_after_incomplete_restore_without_stopping_workers(self):
        controller = Mock(last_reconciled=123)
        (self.base / "stations.json").write_text(json.dumps({**CONFIG, USB: {"name": "USB"}}))
        attempts = []
        def wait(_):
            attempts.append(controller.last_reconciled)
            inputs.save(CONFIG)
        with patch.object(server, "closing") as stop, patch.object(server, "wake") as wake, \
                patch.object(server, "detector_settings"), patch.object(server, "discover", return_value={}), \
                patch.object(server.station_mode, "read", return_value={"embedded": False}), \
                patch.object(server, "BROWSING"), patch.object(server, "stop_worker") as stopped, \
                patch.object(server, "reconcile", return_value=True) as reconcile:
            stop.is_set.side_effect = [False, False, True]
            wake.wait.side_effect = wait
            server.maintain(controller)
        stopped.assert_not_called()
        reconcile.assert_called_once()
        self.assertIsNone(attempts[0])
        self.assertIsNotNone(attempts[1])

    def test_failed_launch_does_not_block_other_inputs_or_report_success(self):
        devices = {USB: {"selector": ":1,0"}}
        with patch.object(inputs, "start_worker", side_effect=[KeyError("models"), None]) as start:
            self.assertFalse(inputs.reconcile(CONFIG, devices, {}, {}))
            self.assertEqual([call.args[0] for call in start.call_args_list], ["primary", USB])
            self.assertTrue(inputs.reconcile(CONFIG, devices, {}, {}, paused=True))

    @unittest.skipUnless(yaml, "requires the recorder's PyYAML")
    def test_incomplete_primary_yaml_never_overwrites_usb_config(self):
        path = self.base / "config.yaml"
        usb_config = self.base / USB / ".config/birdnet-go/config.yaml"
        usb_config.parent.mkdir(parents=True)
        usb_config.write_text("last working version")
        with patch.object(inputs, "PRIMARY_CONFIG", path), patch.object(inputs.subprocess, "Popen") as spawn:
            for contents in ("", "models: [", "realtime: {}"):
                path.write_text(contents)
                self.assertFalse(inputs.reconcile({USB: CONFIG[USB]}, {USB: {"selector": ":1,0"}}, {}, {}))
                self.assertEqual(usb_config.read_text(), "last working version")
            spawn.assert_not_called()

    def test_health_checks_thread_and_last_success_and_requests_restart_on_exit(self):
        controller = object.__new__(server.Server)
        controller.maintenance = Mock()
        for alive, stamp, expected in ((True, None, 503), (True, 95, 204), (True, 0, 503), (False, 95, 503)):
            with self.subTest(alive=alive, stamp=stamp), patch.object(server.time, "monotonic", return_value=100):
                controller.last_reconciled = stamp
                controller.maintenance.is_alive.return_value = alive
                request = Mock(path="/health", server=controller)
                server.Handler.do_GET(request)
                request.send_response.assert_called_once_with(expected)
                if alive:
                    controller.service_actions()
                else:
                    with self.assertRaises(RuntimeError):
                        controller.service_actions()

    def test_worker_exit_marks_fresh_supervisor_unhealthy_until_reconciled(self):
        controller = object.__new__(server.Server)
        controller.maintenance = Mock()
        controller.last_reconciled = server.time.monotonic()
        process = Mock()
        process.poll.return_value = 1
        server.workers[USB] = {"process": process}
        self.assertFalse(controller.healthy())
        process.poll.return_value = None
        self.assertTrue(controller.healthy())

    @unittest.skipUnless(yaml, "requires the recorder's PyYAML")
    def test_compose_probe_requires_success_from_supervisor(self):
        template = yaml.safe_load((HERE / "compose.yaml.in").read_text())
        command = template["services"]["recorder"]["healthcheck"]["test"]
        self.assertEqual(command[:3], ["CMD", "python3", "-c"])
        for status, code in ((204, 0), (503, 1)):
            with self.subTest(status=status), patch("socket.socket") as socket:
                client = socket.return_value.__enter__.return_value
                client.makefile.return_value = BytesIO(f"HTTP/1.0 {status} probe\r\n\r\n".encode())
                with self.assertRaises(SystemExit) as exit_status:
                    exec(command[3], {})
                self.assertEqual(exit_status.exception.code, code)
                client.sendall.assert_called_once_with(b"GET /health HTTP/1.0\r\n\r\n")


if __name__ == "__main__":
    unittest.main()
