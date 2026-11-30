import json
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_folders.live_service import LiveService
from local_folders.manager import Manager, ManagerError
from local_folders.reader import Denied, Service


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="folders with spaces '")
        self.base = Path(self.temp.name).resolve()
        self.engine = self.base / "engine"
        (self.engine / "_internal").mkdir(parents=True)
        (self.engine / "_internal/public-runtime").write_text("public")
        (self.engine / "LocalFoldersAgent").write_text("public executable")
        (self.engine / "runtime-key").write_text("private test credential")
        (self.engine / "bin").mkdir()
        (self.engine / "bin/tunnel-client").write_text("do not export")
        self.manager = Manager(self.base / "settings", self.engine)
        preflight = patch.object(self.manager.gemini, "preflight")
        preflight.start()
        self.addCleanup(preflight.stop)
        self.project = self.base / "project"
        self.project.mkdir()
        (self.project / "test.txt").write_text("public fixture")
        self.entry = {"id": "fixture", "name": "Fixture", "root": str(self.project), "exclude": []}

    def tearDown(self):
        self.temp.cleanup()

    def test_export_is_standalone_secret_free_and_shell_quoted(self):
        self.manager.gemini.prepare([self.entry])
        state = self.manager.gemini.state()
        self.assertTrue(state["enabled"])
        command = shlex.split(state["command"])
        self.assertEqual(command, ["/bin/sh", str(self.manager.gemini.launcher)])
        arguments = shlex.split(self.manager.gemini.launcher.read_text().splitlines()[-1])[1:]
        self.assertTrue(Path(arguments[0]).is_file())
        self.assertTrue((Path(arguments[0]).parent / "_internal/public-runtime").is_file())
        self.assertEqual(arguments[1:], ["serve-gemini", "--config", str(self.manager.gemini.config)])
        self.assertEqual(list(self.manager.gemini.root.rglob("runtime-key")), [])
        self.assertEqual(list(self.manager.gemini.root.rglob("tunnel-client")), [])
        self.assertEqual(self.manager.gemini.config.stat().st_mode & 0o777, 0o600)

    def test_existing_session_observes_pause_resume_and_root_revocation(self):
        self.manager.gemini.prepare([self.entry])
        live = LiveService(self.manager.gemini.config)
        self.assertIn("fixture", json.dumps(live.call("list_projects", {})))
        self.manager.gemini.sync([], enabled=False)
        with self.assertRaisesRegex(Denied, "paused"):
            live.call("read_file", {"project": "fixture", "path": "test.txt"})
        self.manager.gemini.sync([], enabled=True)
        with self.assertRaisesRegex(Denied, "Unknown project"):
            live.call("read_file", {"project": "fixture", "path": "test.txt"})
        self.manager.gemini.sync([self.entry], enabled=True)
        self.assertIn("public fixture", json.dumps(live.call("read_file", {"project": "fixture", "path": "test.txt"})))

    def test_revocation_during_request_discards_result(self):
        self.manager.gemini.prepare([self.entry])
        def revoke(*args):
            self.manager.gemini.sync([], enabled=False)
            return {"text": "must not escape"}
        with patch.object(Service, "call", side_effect=revoke), self.assertRaisesRegex(Denied, "changed"):
            LiveService(self.manager.gemini.config).call("list_projects", {})

    def test_gemini_only_save_needs_no_openai_setup_and_syncs_shared_roots(self):
        self.manager.gemini.prepare([self.entry])
        payload = {"revision": self.manager.load()[1], "projects": [self.entry]}
        with patch.object(self.manager, "connection", side_effect=AssertionError("No ChatGPT lookup")), \
             patch.object(self.manager, "start", side_effect=AssertionError("No ChatGPT credentials")):
            self.manager.apply(payload, gemini_only=True)
        self.assertEqual(json.loads(self.manager.gemini.config.read_text())["projects"], [self.entry])
        self.manager.gemini.sync([], enabled=False)
        payload = {"revision": self.manager.load()[1], "projects": []}
        self.manager.apply(payload, gemini_only=True)
        self.assertFalse(self.manager.gemini.state()["enabled"])

    def test_missing_or_symlinked_permissions_fail_closed(self):
        self.manager.gemini.prepare([self.entry])
        live = LiveService(self.manager.gemini.config)
        self.manager.gemini.config.unlink()
        with self.assertRaises(OSError):
            live.call("list_projects", {})
        self.manager.gemini.config.symlink_to(self.manager.config)
        with self.assertRaises(OSError):
            live.call("list_projects", {})

    def test_failed_startup_check_revokes_previous_gemini_scope(self):
        self.manager.gemini.prepare([self.entry])
        with patch.object(self.manager.gemini, "preflight", side_effect=ManagerError("Startup failed")), self.assertRaises(ManagerError):
            self.manager.gemini.prepare([self.entry])
        self.assertFalse(self.manager.gemini.state()["enabled"])
        self.assertEqual(json.loads(self.manager.gemini.config.read_text())["projects"], [])


if __name__ == "__main__":
    unittest.main()
