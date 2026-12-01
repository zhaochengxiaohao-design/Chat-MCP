import codecs
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_folders.chatgpt.edits import EditStore, PENDING_SECONDS
from local_folders import reader
from local_folders.reader import Denied
from local_folders.storage import atomic_write


class EditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "selected"
        self.project.mkdir()
        self.private = self.base / "settings"
        self.private.mkdir(mode=0o700)
        self.store = EditStore(self.private / "projects.json")
        self.entry = {"id": "sample", "root": str(self.project), "exclude": ["excluded"]}
        self.save_config()
        self.store.enable()
        self.request_id = "intent-001"

    def save_config(self, *entries):
        atomic_write(self.store.config, json.dumps({"projects": [self.entry, *entries]}).encode())

    def mode(self, mode, project="sample"):
        previous = self.store.local_snapshot()["modes"][project]
        revision = hashlib.sha256(self.store.config.read_bytes()).hexdigest()
        self.store.set_mode(project, mode, previous, revision)

    def submit(self, action="create", path="note.md", old="", new="hello\n", request_id=None):
        expected = "" if action == "create" else hashlib.sha256(
            (self.project / path).read_bytes().decode("utf-8-sig").encode()).hexdigest()
        return self.store.submit(request_id or self.request_id, "sample", path, action, expected, old, new)

    def test_default_requires_real_local_preview_and_single_use_decision(self):
        result = self.submit()
        self.assertEqual(result["status"], "pending")
        self.assertNotIn("review_token", result)
        self.assertFalse((self.project / "note.md").exists())
        with self.assertRaises(Denied):
            self.store.review(self.request_id, "approve", "chat-says-approved")
        preview = self.store.review(self.request_id)
        self.assertEqual((preview["before"], preview["after"]), ("", "hello\n"))
        token = preview["review_token"]
        self.assertEqual(self.store.review(self.request_id, "approve", token)["status"], "applied")
        path = self.project / "note.md"
        path.write_text("edited locally")
        self.assertEqual(self.submit()["status"], "applied")
        self.assertEqual(self.store.review(self.request_id, "approve", token)["status"], "applied")
        self.assertEqual(path.read_text(), "edited locally")
        self.assertNotIn("new", self.store._record(self.request_id))

    def test_rejection_and_duplicate_intent(self):
        self.submit()
        self.assertEqual(self.submit()["status"], "pending")
        self.assertEqual(len(self.store.local_snapshot()["pending"]), 1)
        with self.assertRaises(Denied):
            self.submit(new="changed payload")
        self.assertEqual(self.store.review(self.request_id, "reject", self.store.review(self.request_id)["review_token"])["status"], "rejected")
        self.assertFalse((self.project / "note.md").exists())

    def test_auto_distinguishes_docs_code_manifests_and_delete(self):
        self.mode("auto")
        self.assertEqual(self.submit()["status"], "applied")
        for i, path in enumerate(("test.py", "AGENTS.md", "CMakeLists.txt", "requirements-dev.txt")):
            with self.subTest(path=path):
                self.assertEqual(self.submit(path=path, request_id=f"guarded-{i}")["status"], "pending")
                self.assertFalse((self.project / path).exists())
        self.assertEqual(self.submit("replace", old="hello", new="hi", request_id="doc-edit")["status"], "applied")
        self.assertEqual(self.submit("delete", new="", request_id="delete-doc")["status"], "pending")
        self.assertEqual(self.submit(path="long.md", new="x" * 4097, request_id="large-doc")["status"], "pending")

    def test_full_create_replace_delete_preserves_other_bytes_bom_mode_crlf(self):
        self.mode("full")
        path = self.project / "sample.py"
        self.assertEqual(self.submit(path=path.name, new="new", request_id="new-code")["status"], "applied")
        path.write_bytes(codecs.BOM_UTF8 + b"# header\r\nx=1\r\nx=2\r\n# tail\r\n")
        path.chmod(0o750)
        self.assertEqual(self.submit("replace", path.name, "x=1\nx=2", "x=3\nx=4")["status"], "applied")
        self.assertEqual(path.read_bytes(), codecs.BOM_UTF8 + b"# header\r\nx=3\r\nx=4\r\n# tail\r\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o750)
        self.assertEqual(self.submit("delete", path.name, new="", request_id="delete-code")["status"], "applied")
        self.assertFalse(path.exists())

    def test_wrong_hash_ambiguous_span_and_create_overwrite(self):
        self.mode("full")
        (self.project / "note.md").write_text("aaa")
        for call in [
                lambda: self.submit(),
                lambda: self.submit("replace", old="aa", new="z"),
                lambda: self.store.submit(self.request_id, "sample", "note.md", "delete", "0" * 64)]:
            with self.assertRaises(Denied):
                call()
        self.assertEqual((self.project / "note.md").read_text(), "aaa")

    def test_competing_approvals_and_external_edit(self):
        file = self.project / "note.md"
        file.write_text("initial")
        for i in range(2):
            self.submit("replace", old="initial", new="proposed", request_id=f"intent-00{i}")
        def approve(i):
            rid = f"intent-00{i}"
            preview = self.store.review(rid)
            return self.store.review(rid, "approve", preview.get("review_token"))["status"]
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(set(pool.map(approve, range(2))), {"applied", "conflict"})
        self.submit("delete", new="", request_id="external-editor")
        token = self.store.review("external-editor")["review_token"]
        file.write_text("new local work")
        self.assertEqual(self.store.review("external-editor", "approve", token)["status"], "conflict")
        self.assertEqual(file.read_text(), "new local work")

    def test_pause_scope_change_and_mode_switch_invalidate_pending(self):
        self.submit()
        self.store.pause()
        self.assertEqual(self.store.status(self.request_id)["status"], "cancelled")
        with self.assertRaises(Denied):
            self.submit(request_id="after-pause")
        self.store.enable()
        self.submit(request_id="after-resume")
        self.mode("full")
        self.assertEqual(self.store.status("after-resume")["status"], "cancelled")
        self.mode("ask")
        self.submit(request_id="scope-edit")
        atomic_write(self.store.config, b'{"projects":[]}')
        self.assertEqual(self.store.review("scope-edit")["status"], "conflict")
        self.assertFalse((self.project / "note.md").exists())

    def test_traversal_excluded_paths_links_and_secret_text_in_full(self):
        self.mode("full")
        outside = self.base / "other"
        outside.mkdir()
        target = outside / "original.txt"
        target.write_text("outside")
        (self.project / "symlink.txt").symlink_to(target)
        (self.project / "alias").symlink_to(outside)
        os.link(target, self.project / "hard.txt")
        (self.project / "EXCLUDED").mkdir()
        for path in ("/note.md", "../note.md", ".git/a.txt", "private-key.txt", "alias/a.md",
                     "EXCLUDED/note.md", "symlink.txt", "hard.txt", "X.app/Contents/a.md", "bad\nfile.txt"):
            with self.subTest(path=path), self.assertRaises((Denied, OSError)):
                self.submit(path=path)
        for content in ("example_api_key=synthetic", "[REDACTED]", "a\0b"):
            with self.assertRaises(Denied):
                self.submit(new=content)
        self.assertEqual(target.read_text(), "outside")

    def test_changed_root_or_parent_cannot_receive_pending_creation(self):
        folder = self.project / "docs"
        folder.mkdir()
        self.submit(path="docs/a.txt")
        token = self.store.review(self.request_id)["review_token"]
        folder.rename(self.base / "moved")
        folder.mkdir()
        self.assertEqual(self.store.review(self.request_id, "approve", token)["status"], "conflict")
        self.project.rename(self.base / "old-root")
        self.project.mkdir()
        with self.assertRaises(Denied):
            self.submit(request_id="new-root")
        self.assertFalse((self.project / "note.md").exists())

    def test_expiry_capacity_and_interrupted_commit_are_fail_closed(self):
        self.submit()
        with patch("local_folders.chatgpt.edits.MAX_PENDING", 1), self.assertRaises(Denied):
            self.submit(request_id="over-limit")
        with patch("local_folders.chatgpt.edits.time.time", return_value=time.time() + PENDING_SECONDS + 1):
            self.assertEqual(self.store.review(self.request_id)["status"], "expired")
        self.mode("full")
        with patch("local_folders.chatgpt.edits.commit", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.submit(request_id="interrupted")
        self.assertEqual(self.submit(request_id="interrupted")["status"], "unknown")
        self.assertFalse((self.project / "note.md").exists())

    def test_private_records_readonly_files_and_stale_mode(self):
        self.submit()
        for path in self.store.requests.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(Denied):
            revision = hashlib.sha256(self.store.config.read_bytes()).hexdigest()
            self.store.set_mode("sample", "full", "auto", revision)
        file = self.project / "protected.md"
        file.write_text("protected")
        file.chmod(0o444)
        with self.assertRaises(Denied):
            self.submit("delete", file.name, new="", request_id="protected-file")

    def test_racing_create_never_replaces_an_existing_entry(self):
        from local_folders.chatgpt import edit_files
        self.mode("full")
        original = edit_files.os.link
        def racing_create(source, dest, **kwargs):
            (self.project / dest).write_text("local editor")
            return original(source, dest, **kwargs)
        with patch.object(edit_files.os, "link", side_effect=racing_create):
            self.assertEqual(self.submit()["status"], "conflict")
        self.assertEqual((self.project / "note.md").read_text(), "local editor")
        self.assertEqual(list(self.project.glob(".chat-mcp-*")), [])

    def test_temp_write_failure_preserves_original(self):
        self.mode("full")
        file = self.project / "note.md"
        file.write_text("before")
        with patch("local_folders.chatgpt.edit_files.copy_metadata", side_effect=OSError("unavailable")):
            self.assertEqual(self.submit("replace", old="before", new="after")["status"], "unknown")
        self.assertEqual(file.read_text(), "before")
        self.assertEqual(list(self.project.glob(".chat-mcp-*")), [])

    def test_interrupted_receipt_does_not_reapply_or_claim_conflict(self):
        self.submit()
        token = self.store.review(self.request_id)["review_token"]
        with patch.object(self.store, "_finish", side_effect=OSError("receipt unavailable")), self.assertRaises(OSError):
            self.store.review(self.request_id, "approve", token)
        self.assertEqual((self.project / "note.md").read_text(), "hello\n")
        self.assertEqual(self.store.status(self.request_id)["status"], "unknown")

    def test_folder_modes_are_independent_and_new_folders_default_to_ask(self):
        notes, code = self.base / "notes", self.base / "code"
        notes.mkdir()
        code.mkdir()
        self.save_config({"id": "notes", "root": str(notes)}, {"id": "code", "root": str(code)})
        self.store.enable()
        self.mode("auto", "notes")
        self.submit()
        self.store.submit("code-pending", "code", "example.py", "create", new_text="text")
        self.mode("full", "code")
        self.assertEqual(self.store.status("code-pending")["status"], "cancelled")
        self.assertEqual(self.store.status(self.request_id)["status"], "pending")
        for folder, path in (("notes", "note.md"), ("code", "example.py")):
            result = self.store.submit("write-" + folder, folder, path, "create", new_text="text")
            self.assertEqual(result["status"], "applied")
        self.assertFalse((self.project / "note.md").exists())

    def test_child_policy_applies_even_when_parent_has_full_access(self):
        child = self.project / "Notes"
        child.mkdir()
        self.save_config({"id": "child", "root": str(child)})
        self.store.enable()
        self.mode("full")
        for path in ("Notes/change.txt", "notes/change.txt"):
            with self.assertRaisesRegex(Denied, "另一个已选文件夹"):
                self.submit(path=path)
        result = self.store.submit("child-edit", "child", "change.txt", "create", new_text="text")
        self.assertEqual(result["status"], "pending")
        self.assertFalse((child / "change.txt").exists())

    def test_legacy_mode_migrates_only_existing_folders(self):
        revision = hashlib.sha256(self.store.config.read_bytes()).hexdigest()
        previous = {"mode": "auto", "revision": revision, "roots": {}}
        atomic_write(self.store.policy, json.dumps(previous).encode())
        self.assertEqual(self.store.local_snapshot()["modes"], {"sample": "auto"})
        self.store.pause()
        new_folder = self.base / "new"
        new_folder.mkdir()
        self.save_config({"id": "new", "root": str(new_folder)})
        self.store.enable()
        self.assertEqual(self.store.local_snapshot()["modes"], {"sample": "auto", "new": "ask"})
        with self.assertRaises(Denied):
            self.store.set_mode("sample", "full", "auto", revision)

    def test_edits_fill_the_tunnel_and_stop_at_the_file_cap(self):
        self.mode("full")
        body = "HEAD\n" + ("a" * (2 * 1024 * 1024))
        path = self.project / "note.md"
        path.write_text(body)
        self.assertEqual(self.submit("replace", old="HEAD", new="TAIL", request_id="wide-span")["status"], "applied")
        self.assertTrue(path.read_text().startswith("TAIL\n"))
        path.write_text("Z" * (reader.READ_FILE + 1))
        with self.assertRaises(Denied):
            self.submit("replace", old="ZZZZ", new="YYYY", request_id="over-file")
        with self.assertRaises(Denied):
            self.submit(path="too.md", new="\\" * (reader.CHATGPT_MESSAGE // 2 + 4096), request_id="create-over")
        near = "q" * (reader.CHATGPT_MESSAGE - 64 * 1024)
        self.assertEqual(self.submit(path="ceiling.md", new=near, request_id="create-ceiling")["status"], "applied")
        self.assertEqual((self.project / "ceiling.md").stat().st_size, len(near))
