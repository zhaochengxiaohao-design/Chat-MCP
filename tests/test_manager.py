import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_folders.chatgpt.manager import Manager
from local_folders.storage import ManagerError, atomic_write


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        self.manager = Manager(self.base / "settings", self.base / "engine")
        self.project = self.base / "project"
        self.project.mkdir()
        self.entry = {"id": "fixture", "name": "Fixture", "root": str(self.project), "exclude": []}

    def tearDown(self):
        self.temporary.cleanup()

    def payload(self, projects):
        return {"revision": self.manager.load()[1], "projects": projects}

    def test_empty_first_launch_and_secret_absent_from_snapshot(self):
        with patch.object(self.manager, "connection", return_value={"known": True, "running": False}):
            data = self.manager.snapshot()
        self.assertEqual(data["projects"], [])
        self.assertFalse(data["connection_settings"]["configured"])
        self.assertNotIn("runtime_key", data)
        self.assertEqual(self.manager.config.stat().st_mode & 0o777, 0o600)

    def test_rejects_home_disk_parent_and_settings_directory(self):
        for root in [Path.home(), Path.home().parent, Path("/"), self.manager.root, self.base]:
            with self.subTest(root=root), self.assertRaises(ManagerError):
                self.manager.normalize([{**self.entry, "root": str(root)}])

    def test_stale_revision_and_unknown_state_do_not_mutate(self):
        before = self.manager.config.read_bytes()
        with self.assertRaises(ManagerError):
            self.manager.apply({"revision": "outdated", "projects": [self.entry]})
        with patch.object(self.manager, "connection", side_effect=ManagerError("Unknown")), self.assertRaises(ManagerError):
            self.manager.apply(self.payload([self.entry]))
        self.assertEqual(before, self.manager.config.read_bytes())

    def test_stop_before_revoke_and_restart_after_save(self):
        events = []
        with patch.object(self.manager, "connection", return_value={"running": True}), \
             patch.object(self.manager, "stop", side_effect=lambda: events.append(self.manager.load()[0]["projects"])), \
             patch.object(self.manager, "start", side_effect=lambda: events.append(self.manager.load()[0]["projects"])):
            self.manager.apply(self.payload([self.entry]))
        self.assertEqual(events, [[], [self.entry]])

    def test_failed_stop_preserves_scope(self):
        before = self.manager.config.read_bytes()
        with patch.object(self.manager, "connection", return_value={"running": True}), \
             patch.object(self.manager, "stop", side_effect=ManagerError("Still running")), self.assertRaises(ManagerError):
            self.manager.apply(self.payload([self.entry]))
        self.assertEqual(before, self.manager.config.read_bytes())

    def test_empty_list_never_restarts_and_failure_still_returns_saved_scope(self):
        with patch.object(self.manager, "connection", return_value={"running": False}), \
             patch.object(self.manager, "stop"), patch.object(self.manager, "start", side_effect=ManagerError("Offline")) as start:
            self.assertIn("已保存", self.manager.apply(self.payload([self.entry]), connect=True))
            self.assertEqual(self.manager.load()[0]["projects"], [self.entry])
            self.manager.apply(self.payload([]), connect=True)
            self.assertEqual(start.call_count, 1)

    def test_credential_stays_out_of_arguments_and_snapshot(self):
        ident = "tunnel_" + "1" * 32
        key = "sk-" + "synthetic_test_value_" * 2
        with patch.object(self.manager, "stop"):
            self.manager.configure({"tunnel_id": ident, "runtime_key": key})
        self.assertEqual(self.manager.key_file.stat().st_mode & 0o777, 0o600)
        atomic_write(self.manager.config, json.dumps({"projects": [self.entry]}).encode())
        with patch.object(self.manager, "connection", return_value={"running": False}), \
             patch.object(self.manager, "stop"), patch.object(self.manager, "environment", return_value={}), \
             patch.object(self.manager, "client_json", return_value=(0, {}, "")) as client:
            self.manager.start()
        self.assertNotIn(key, str(client.call_args.args))
        self.assertEqual(client.call_args.kwargs["env"]["CONTROL_PLANE_API_KEY"], key)
        with patch.object(self.manager, "connection", return_value={"running": False}):
            self.assertNotIn(key, json.dumps(self.manager.snapshot()))

    def test_switching_tunnel_requires_a_new_key(self):
        with patch.object(self.manager, "stop"):
            self.manager.configure({"tunnel_id": "tunnel_" + "1" * 32, "runtime_key": "sk-" + "synthetic_test_value_" * 2})
            with self.assertRaisesRegex(ManagerError, "对应"):
                self.manager.configure({"tunnel_id": "tunnel_" + "2" * 32, "runtime_key": ""})

    def test_stale_health_never_means_connected(self):
        with patch.object(self.manager, "managed", return_value={"process_running": True, "health_url_file": "health"}), \
             patch.object(self.manager, "health", return_value={"result": "ok", "control_plane_poll": {"ok": True, "value": 1}}):
            self.assertFalse(self.manager.connection()["connected"])

    def test_edit_store_failure_does_not_block_stopping_the_tunnel(self):
        with patch.object(self.manager.edits, "pause", side_effect=OSError("unavailable")), \
             patch.object(self.manager, "stop_tunnel") as stop, self.assertRaises(OSError):
            self.manager.stop()
        stop.assert_called_once()

    def test_symlinked_config_or_key_is_rejected(self):
        target = self.base / "target"
        target.write_text("secret")
        self.manager.config.unlink()
        self.manager.config.symlink_to(target)
        with self.assertRaises(OSError):
            self.manager.load()
        self.manager.key_file.symlink_to(target)
        with self.assertRaises(OSError):
            self.manager.runtime_key()


if __name__ == "__main__":
    unittest.main()
