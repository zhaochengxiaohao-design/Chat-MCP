import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from local_folders.gemini.manager import Manager
from local_folders.chatgpt.manager import Manager as ChatGPTManager
from local_folders.live_service import LiveService
from local_folders.storage import ManagerError, atomic_write
from local_folders.reader import Denied, Service


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="folders with spaces '")
        self.base = Path(self.temp.name).resolve()
        self.engine = self.base / 'engine'
        (self.engine / '_internal').mkdir(parents=True)
        (self.engine / 'LocalFoldersAgent').write_text('public executable')
        self.manager = Manager(self.base / 'gemini', self.engine)
        preflight = patch.object(self.manager, 'preflight')
        preflight.start()
        self.addCleanup(preflight.stop)
        self.project = self.base / 'project'
        self.project.mkdir()
        (self.project / 'test.txt').write_text('public fixture')
        self.entry = {'id': 'fixture', 'name': 'Fixture', 'root': str(self.project), 'exclude': []}
        self.save([self.entry])

    def tearDown(self):
        self.temp.cleanup()

    def save(self, projects, connect=False):
        return self.manager.apply({'revision': self.manager.load()[1], 'projects': projects}, connect=connect)

    def test_stable_command_is_shell_quoted_and_uses_own_permissions(self):
        self.manager.start()
        self.assertEqual(shlex.split(self.manager.state()['command']), ['/bin/sh', str(self.manager.launcher)])
        arguments = shlex.split(self.manager.launcher.read_text().splitlines()[-1])[1:]
        self.assertEqual(arguments, [str(self.engine / 'LocalFoldersAgent'), 'serve', '--config', str(self.manager.permissions)])
        self.assertEqual(self.manager.permissions.stat().st_mode & 0o777, 0o600)
        self.assertEqual(set(self.manager.snapshot()) & {'connection_settings', 'chatgpt_setup', 'runtime_key'}, set())
        self.assertFalse((self.manager.root / 'connection.json').exists())
        self.assertFalse((self.manager.root / 'runtime-key').exists())

    def test_existing_session_observes_pause_resume_and_root_revocation(self):
        self.manager.start()
        live = LiveService(self.manager.permissions)
        self.assertIn('fixture', json.dumps(live.call('list_projects', {})))
        self.manager.stop()
        with self.assertRaisesRegex(Denied, 'paused'):
            live.call('read_file', {'project': 'fixture', 'path': 'test.txt'})
        self.manager.start()
        self.assertIn('public fixture', json.dumps(live.call('read_file', {'project': 'fixture', 'path': 'test.txt'})))
        self.save([])
        with self.assertRaisesRegex(Denied, 'paused'):
            live.call('read_file', {'project': 'fixture', 'path': 'test.txt'})

    def test_revocation_during_request_discards_result(self):
        self.manager.start()
        def revoke(*args):
            self.manager.stop()
            return {'text': 'must not escape'}
        with patch.object(Service, 'call', side_effect=revoke), self.assertRaisesRegex(Denied, 'changed'):
            LiveService(self.manager.permissions).call('list_projects', {})

    def test_apps_save_and_pause_without_touching_each_others_files(self):
        other = ChatGPTManager(self.base / 'chatgpt', self.base / 'other-engine')
        atomic_write(other.key_file, b'private fixture')
        other_before = {p.name: p.read_bytes() for p in other.root.iterdir() if p.is_file()}
        self.manager.start()
        self.manager.stop()
        self.save([self.entry], connect=True)
        self.assertEqual(other_before, {p.name: p.read_bytes() for p in other.root.iterdir() if p.is_file()})
        own_before = {p.name: p.read_bytes() for p in self.manager.root.iterdir() if p.is_file()}
        with patch.object(other, 'connection', return_value={'running': False}), patch.object(other, 'stop'):
            other.apply({'revision': other.load()[1], 'projects': []})
        self.assertEqual(own_before, {p.name: p.read_bytes() for p in self.manager.root.iterdir() if p.is_file()})
        self.assertNotEqual(self.manager.support_directory, other.support_directory)

    def test_missing_or_symlinked_permissions_fail_closed(self):
        self.manager.start()
        live = LiveService(self.manager.permissions)
        self.manager.permissions.unlink()
        with self.assertRaises(OSError):
            live.call('list_projects', {})
        self.manager.permissions.symlink_to(self.manager.config)
        with self.assertRaises(OSError):
            live.call('list_projects', {})

    def test_failed_startup_check_revokes_previous_scope(self):
        self.manager.start()
        with patch.object(self.manager, 'preflight', side_effect=ManagerError('Startup failed')):
            warning = self.save([self.entry], connect=True)
        self.assertIn('已保存', warning)
        self.assertFalse(self.manager.state()['enabled'])
        self.assertEqual(self.manager.load()[0]['projects'], [self.entry])

    def test_stale_revision_does_not_pause_or_change_valid_scope(self):
        self.manager.start()
        before = self.manager.permissions.read_bytes()
        with self.assertRaises(ManagerError):
            self.manager.apply({'revision': 'stale', 'projects': []})
        self.assertEqual(self.manager.permissions.read_bytes(), before)

    def test_cannot_authorize_either_apps_settings(self):
        fake_home = self.base / 'home'
        for name in ('ChatGPTLocalFolders', 'GeminiLocalFolders'):
            protected = fake_home / 'Library/Application Support' / name
            protected.mkdir(parents=True)
            with patch.object(Path, 'home', return_value=fake_home), self.assertRaises(ManagerError):
                self.manager.normalize([{**self.entry, 'root': str(protected)}])

    def test_gemini_starts_without_site_packages_and_imports_no_chatgpt(self):
        source = str(Path(__file__).resolve().parents[1] / 'src')
        script = (
            'import sys; sys.path.insert(0, sys.argv[1]); '
            'from local_folders.gemini.manager import Manager; '
            'import json; print(json.dumps(Manager(sys.argv[2]).snapshot())); '
            "assert not any(x.startswith(('mcp', 'pydantic', 'local_folders.chatgpt')) for x in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-S', '-c', script, source, str(self.base / 'stdlib-only')],
                                capture_output=True, text=True, check=True)
        snapshot = json.loads(result.stdout)
        self.assertTrue(snapshot['ok'])
        self.assertEqual(snapshot['projects'], [])


if __name__ == '__main__':
    unittest.main()
