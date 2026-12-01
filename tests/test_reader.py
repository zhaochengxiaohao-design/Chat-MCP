import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from local_folders import reader
from local_folders.reader import Service, Denied, TOOLS, redact, tool_result


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.project = self.base / "project"
        self.project.mkdir()
        (self.project / "src").mkdir()
        (self.project / "README.md").write_text("# Example\nLive project docs\n", encoding="utf-8")
        (self.project / "src/main.py").write_text("class Router:\n    def route(self):\n        return 1\n", encoding="utf-8")
        (self.project / "package.json").write_text('{"dependencies":{"example":"1"}}', encoding="utf-8")
        (self.project / "go.mod").write_text("module example\ngo 1.23\n", encoding="utf-8")
        self.config = self.base / "projects.json"
        self.config.write_text(json.dumps({"projects": [{"id": "test", "root": str(self.project)}]}))
        self.service = Service(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, tool_name, **args):
        return self.service.call(tool_name, {"project": "test", **args})

    def git(self, *args):
        env = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
               "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        return subprocess.check_output(["git", "-c", "core.hooksPath=" + os.devnull, *args], cwd=str(self.project), env=env, stderr=subprocess.DEVNULL)

    def init_git(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture commit")

    def test_all_tools_are_read_only(self):
        self.assertEqual(len(TOOLS), 13)
        for tool in TOOLS:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])

    def test_tree_and_pagination(self):
        first = self.call("get_project_tree", limit=2)
        self.assertEqual(len(first["items"]), 2)
        self.assertEqual(first["next_offset"], 2)
        rest = self.call("get_project_tree", offset=2, limit=2)
        self.assertEqual(len(rest["items"]), 2)

    def test_live_read_and_original_line_numbers(self):
        result = self.call("read_file", path="src/main.py", start_line=2, line_count=1)
        self.assertEqual(result["lines"][0]["line"], 2)
        self.assertEqual(result["next_line"], 3)
        (self.project / "src/main.py").write_text("new content\n")
        self.assertEqual(self.call("read_file", path="src/main.py")["text"], "new content")

    def test_unknown_project_and_extra_args(self):
        with self.assertRaises(Denied):
            self.service.call("read_file", {"project": "missing", "path": "README.md"})
        with self.assertRaises(Denied):
            self.call("get_project_tree", shell="cat")

    def test_traversal_and_absolute_paths(self):
        for path in ("../outside.txt", "/etc/passwd", "src/../../outside.txt", "src/../README.md", "C:\\secret.txt", "src\\main.py", "src//main.py", "src/./main.py"):
            with self.subTest(path=path), self.assertRaises((Denied, OSError)):
                self.call("read_file", path=path)

    def test_excluded_files_are_unreadable_and_unsearchable(self):
        for name in (".env", "credentials.json", "secret.py", "private-key.txt", "server.log", "auth.json"):
            (self.project / name).write_text("SENSITIVE_FIXTURE")
        (self.project / "node_modules").mkdir()
        (self.project / "node_modules/example.js").write_text("SENSITIVE_FIXTURE")
        self.assertEqual(self.call("search_code", query="SENSITIVE_FIXTURE")["items"], [])
        with self.assertRaises(Denied):
            self.call("read_file", path=".env")

    def test_symlinks_and_hardlinks(self):
        outside = self.base / "outside.txt"
        outside.write_text("SENSITIVE_FIXTURE")
        (self.project / "linked.txt").symlink_to(outside)
        (self.project / "linked_dir").symlink_to(self.base, target_is_directory=True)
        os.link(str(outside), str(self.project / "hardlink.txt"))
        for path in ("linked.txt", "linked_dir/outside.txt", "hardlink.txt"):
            with self.subTest(path=path), self.assertRaises((Denied, OSError)):
                self.call("read_file", path=path)
        self.assertFalse(any("link" in x["path"] for x in self.call("get_project_tree")["items"]))

    def test_symlink_swap_fails_closed(self):
        outside = self.base / "other"
        outside.mkdir()
        (outside / "main.py").write_text("SENSITIVE_FIXTURE")
        original_open = os.open
        swapped = []

        def swap(path, *args, **kwargs):
            if path == "src" and not swapped:
                swapped.append(True)
                (self.project / "src").rename(self.project / "old-src")
                (self.project / "src").symlink_to(outside, target_is_directory=True)
            return original_open(path, *args, **kwargs)
        with patch("local_folders.reader.os.open", side_effect=swap), self.assertRaises(OSError):
            self.call("read_file", path="src/main.py")

    def test_fifo_binary_large_invalid_utf8(self):
        (self.project / "binary.txt").write_bytes(b"a\x00b")
        (self.project / "invalid.txt").write_bytes(b"\xff\xfe")
        (self.project / "oversize.txt").write_bytes(b"x" * (reader.READ_FILE + 1))
        os.mkfifo(str(self.project / "pipe.txt"))
        for path in ("binary.txt", "invalid.txt", "oversize.txt", "pipe.txt"):
            with self.subTest(path=path), self.assertRaises((Denied, UnicodeError)):
                self.call("read_file", path=path)
        self.assertNotIn("oversize.txt", [item["path"] for item in self.call("get_project_tree")["items"]])

    def test_search_fetch_and_casefold(self):
        result = self.service.call("search", {"query": "class router"})
        item = result["results"][0]
        fetched = self.service.call("fetch", {"id": item["id"]})
        self.assertIn("class Router", fetched["text"])
        self.assertEqual(self.call("search_code", query="ROUTE")["items"][0]["line"], 1)

    def test_secret_redaction_preserves_lines(self):
        text = "first\n-----BEGIN " + "PRIVATE KEY-----\nmaterial\n-----END PRIVATE KEY-----\nlast\nAPI_KEY = 'privatevalue'\n"
        (self.project / "settings.py").write_text(text)
        result = self.call("read_file", path="settings.py")
        self.assertNotIn("material", result["text"])
        self.assertNotIn("privatevalue", result["text"])
        self.assertEqual(result["lines"][4]["text"], "last")
        self.assertNotIn("my-password", redact("https://user:my-password@example.invalid"))
        self.assertEqual(self.call("search_code", query="privatevalue")["items"], [])

    def test_python_ast_symbol_and_references(self):
        symbol = self.call("find_symbol", name="route")["items"][0]
        self.assertEqual(symbol["method"], "python_ast")
        self.assertEqual(self.call("find_references", name="route")["method"], "literal occurrence candidates; no semantic resolution")

    def test_dependencies_and_summary(self):
        paths = [x["path"] for x in self.call("get_dependencies")["manifests"]]
        self.assertIn("package.json", paths)
        self.assertIn("go.mod", paths)
        self.assertEqual(self.call("get_project_summary")["safe_file_count"], 4)

    def test_invalid_arguments(self):
        for args in ({"offset": -1}, {"limit": True}, {"limit": 10000}, {"limit": "1"}):
            with self.subTest(args=args), self.assertRaises(Denied):
                self.call("get_project_tree", **args)
        self.assertTrue(tool_result(self.service, "unknown", {})["isError"])

    def test_git_changes_and_excluded_diff(self):
        self.init_git()
        (self.project / "src/main.py").write_text("return_value = 2\n")
        (self.project / ".env").write_text("SENSITIVE_FIXTURE")
        self.git("add", "-f", ".env")
        statuses = self.call("git_status")["items"]
        self.assertEqual([x["path"] for x in statuses], ["src/main.py"])
        diff = self.call("git_diff")["diff"]
        self.assertIn("+return_value = 2", diff)
        self.assertNotIn("SENSITIVE_FIXTURE", diff)
        self.git("add", "src/main.py")
        self.assertIn("return_value", self.call("git_diff", mode="staged")["diff"])
        self.assertEqual(self.call("git_diff", mode="unstaged")["diff"], "")

    def test_git_log_omits_credential_commit_message(self):
        self.init_git()
        self.git("commit", "--allow-empty", "-qm", "accidental username and SENSITIVE_FIXTURE")
        output = self.call("git_log")
        self.assertEqual(len(output["commits"]), 2)
        self.assertNotIn("SENSITIVE_FIXTURE", json.dumps(output))

    def test_git_external_diff_is_not_executed(self):
        self.init_git()
        marker = self.base / "marker"
        script = self.base / "evil.sh"
        script.write_text("#!/bin/sh\ntouch '" + str(marker) + "'\n")
        script.chmod(0o755)
        self.git("config", "diff.external", str(script))
        (self.project / "README.md").write_text("changed\n")
        self.call("git_diff")
        self.assertFalse(marker.exists())

    def test_git_deleted_and_renamed_paths(self):
        self.init_git()
        (self.project / "README.md").unlink()
        self.assertIn("-# Example", self.call("git_diff")["diff"])
        self.git("mv", "src/main.py", "src/renamed.py")
        self.assertTrue(any(x["path"] == "src/renamed.py" for x in self.call("git_status")["items"]))

    def test_git_symlink_diff_and_gitfile_rejected(self):
        self.init_git()
        outside = self.base / "outside.txt"
        outside.write_text("SENSITIVE_FIXTURE")
        (self.project / "src/main.py").unlink()
        (self.project / "src/main.py").symlink_to(outside)
        self.assertNotIn("SENSITIVE_FIXTURE", self.call("git_diff")["diff"])
        (self.project / ".git").rename(self.project / "metadata")
        (self.project / ".git").write_text("gitdir: ../other")
        with self.assertRaises(Denied):
            self.call("git_status")

    def test_git_does_not_modify_index(self):
        self.init_git()
        index = self.project / ".git/index"
        before = (index.read_bytes(), index.stat().st_mtime_ns)
        self.call("git_status")
        self.call("git_diff")
        self.call("git_log")
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))

    def test_exclusion_glob(self):
        self.config.write_text(json.dumps({"projects": [{"id": "test", "root": str(self.project), "exclude": ["src/*"]}]}))
        self.service = Service(self.config)
        self.assertEqual(self.call("search_code", query="Router")["items"], [])
        with self.assertRaises(Denied):
            self.call("read_file", path="src/main.py")

    def test_no_project_code_execution(self):
        marker = self.base / "marker"
        (self.project / "setup.py").write_text("open(" + repr(str(marker)) + ", 'w').write('executed')")
        for name, args in (("get_dependencies", {}), ("find_symbol", {"name": "open"}), ("get_project_summary", {})):
            self.call(name, **args)
        self.assertFalse(marker.exists())

    def test_stdio_handshake_and_error_recovery(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read_file", "arguments": {"project": "test", "path": "README.md"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "read_file", "arguments": {"project": "test", "path": "../outside.txt"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
        ]
        data = "not-json\n" + "\n".join(json.dumps(x) for x in requests) + "\n"
        result = subprocess.run([sys.executable, "-B", str(ROOT / "src/local_folders/reader.py"), "--config", str(self.config)], input=data, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(x) for x in result.stdout.splitlines()]
        self.assertEqual(responses[0]["error"]["code"], -32700)
        by_id = {x["id"]: x for x in responses[1:]}
        self.assertEqual(len(by_id[2]["result"]["tools"]), 13)
        self.assertIn("# Example", by_id[3]["result"]["content"][0]["text"])
        self.assertTrue(by_id[4]["result"]["isError"])
        self.assertEqual(by_id[5]["result"], {})

    def test_host_budgets_match_platform_ceilings(self):
        self.assertEqual(reader.TUNNEL_LIMIT, 10 * 1024 * 1024)
        self.assertEqual(reader.HEADROOM_PERCENT, 85)
        self.assertEqual(reader.CHATGPT.message_bytes, (reader.TUNNEL_LIMIT - reader.TUNNEL_MARGIN) * 85 // 100)
        self.assertEqual(reader.GEMINI.token_limit, 850_000)
        self.assertEqual(reader.READ_FILE, (32 * 1024 * 1024) * 85 // 100)
        self.assertEqual(reader.CHATGPT.version, "3.4.3")
        self.assertEqual(reader.GEMINI.version, "3.2.3")

    def test_large_file_is_fully_readable_and_skipped_by_search(self):
        line = "n" * 79 + "\n"
        payload = line * ((1536 * 1024) // len(line)) + "NEEDLE_BIG_FILE\n"
        self.assertGreater(len(payload.encode()), 1024 * 1024)
        (self.project / "wide.txt").write_text(payload)
        self.assertIn("wide.txt", [item["path"] for item in self.call("get_project_tree")["items"]])
        first = self.call("read_file", path="wide.txt")
        self.assertIsNone(first["next_line"])
        self.assertIn("NEEDLE_BIG_FILE", first["text"])
        self.assertNotIn("lines", first)
        self.assertLessEqual(self.rpc_wire(first), reader.CHATGPT.message_bytes)
        missed = self.call("search_code", query="NEEDLE_BIG_FILE")
        self.assertEqual(missed["items"], [])
        self.assertGreaterEqual(missed["skipped_files"], 1)
        symbol = self.call("find_symbol", name="NEEDLE_BIG_FILE")
        self.assertEqual(symbol["items"], [])
        self.assertGreaterEqual(symbol["skipped_files"], 1)

    def test_window_stops_at_serialized_budget(self):
        budget = reader.ReadBudget("probe", "0", message_bytes=48 * 1024)
        reader.use_budget(budget)
        try:
            raw = '"' * 40000
            (self.project / "quotes.txt").write_text(raw)
            first = self.call("read_file", path="quotes.txt")
            self.assertEqual(first["next_line"], 1)
            self.assertGreater(first["next_offset"], 0)
            self.assertLessEqual(self.rpc_wire(first), budget.message_bytes)
            second = self.call("read_file", path="quotes.txt", start_line=first["next_line"], line_offset=first["next_offset"])
            self.assertTrue(raw.startswith(first["text"] + second["text"]))
            self.assertLessEqual(self.rpc_wire(second), budget.message_bytes)
        finally:
            reader.use_budget(reader.CHATGPT)

    def test_long_line_resumes_at_next_offset(self):
        budget = reader.ReadBudget("probe", "0", message_bytes=48 * 1024)
        reader.use_budget(budget)
        try:
            raw = "甲" * (20 * 1024)
            (self.project / "long.txt").write_text(raw)
            first = self.call("read_file", path="long.txt")
            self.assertEqual(first["next_line"], 1)
            self.assertGreater(first["next_offset"], 0)
            self.assertLessEqual(self.rpc_wire(first), budget.message_bytes)
            second = self.call("read_file", path="long.txt", start_line=first["next_line"], line_offset=first["next_offset"])
            self.assertTrue(raw.startswith(first["text"] + second["text"]))
            joined = first["text"] + second["text"]
            while second["next_line"] is not None:
                second = self.call("read_file", path="long.txt", start_line=second["next_line"], line_offset=second.get("next_offset", 0))
                joined += second["text"]
            self.assertEqual(joined, raw)
        finally:
            reader.use_budget(reader.CHATGPT)

    def test_gemini_counts_tokens_and_chatgpt_counts_the_tunnel(self):
        payload = ("g" * 79 + "\n") * 80
        (self.project / "mid.txt").write_text(payload)
        reader.use_budget(reader.ReadBudget("tight", "0", message_bytes=36 * 1024))
        try:
            chatgpt = self.call("read_file", path="mid.txt")
            self.assertIsNotNone(chatgpt["next_line"])
            self.assertLessEqual(self.rpc_wire(chatgpt), 36 * 1024)
        finally:
            reader.use_budget(reader.CHATGPT)
        reader.use_budget(reader.ReadBudget("wide", "0", token_limit=100_000))
        try:
            gemini = self.call("read_file", path="mid.txt")
            self.assertIsNone(gemini["next_line"])
            self.assertEqual(gemini["text"], "\n".join(payload.splitlines()))
            self.assertLessEqual(reader.token_count(reader.measure(gemini["text"])), 100_000)
        finally:
            reader.use_budget(reader.CHATGPT)

    def test_tool_result_clips_by_utf8_bytes(self):
        class Big:
            def call(self, name, arguments):
                return {"text": "甲" * 5000}

        budget = reader.ReadBudget("probe", "0", token_limit=1, max_output=4096)
        reader.use_budget(budget)
        try:
            result = reader.tool_result(Big(), "read_file", {})
            content = result["structuredContent"]
            self.assertTrue(content["truncated"])
            self.assertLessEqual(len(content["preview"].encode("utf-8")), 4096)
        finally:
            reader.use_budget(reader.CHATGPT)

    def rpc_wire(self, result):
        inner = json.dumps(result, ensure_ascii=False, indent=2)
        message = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": inner}], "isError": False}}
        return len(json.dumps(message, ensure_ascii=False).encode())


if __name__ == "__main__":
    unittest.main()
