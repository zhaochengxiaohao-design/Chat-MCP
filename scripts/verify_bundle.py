#!/usr/bin/env python3
"""Check native dependencies and exercise the frozen MCP server without Python/Git on PATH."""
import argparse
import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import tempfile
import time


async def check_service(agent, config, expected, *, launcher=False):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command="/bin/sh" if launcher else str(agent), args=[str(agent)] if launcher else ["serve", "--config", str(config)],
                                   env={"PATH": "/nonexistent", "HOME": str(Path.home())})
    started = time.monotonic()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if launcher:
                elapsed = time.monotonic() - started
                assert elapsed < 4, ("Gemini handshake exceeds host deadline", elapsed)
                print(f"Gemini frozen handshake: {elapsed:.3f}s")
            tools = (await session.list_tools()).tools
            assert len(tools) == 13
            assert all(tool.annotations.readOnlyHint and not tool.annotations.destructiveHint for tool in tools)
            calls = [
                ("list_projects", {}), ("get_project_tree", {"project": "fixture"}),
                ("read_file", {"project": "fixture", "path": "README.md"}),
                ("search_code", {"project": "fixture", "query": "hello"}),
                ("search", {"query": "hello"}), ("fetch", {"id": "fixture:README.md"}),
                ("git_status", {"project": "fixture"}),
                ("git_diff", {"project": "fixture", "mode": "unstaged", "path": "README.md"}),
                ("git_log", {"project": "fixture"}), ("find_symbol", {"project": "fixture", "name": "sample"}),
                ("find_references", {"project": "fixture", "name": "hello"}),
                ("get_dependencies", {"project": "fixture"}), ("get_project_summary", {"project": "fixture"}),
            ]
            for name, arguments in calls:
                result = await session.call_tool(name, arguments)
                assert not result.isError, (name, result)
                if name == "read_file":
                    data = result.structuredContent
                    if data is None:
                        data = json.loads(next(part.text for part in result.content if part.type == "text"))
                    assert expected in json.dumps(data), result.model_dump()
            denied = await session.call_tool("read_file", {"project": "fixture", "path": "../outside.txt"})
            assert denied.isError
            original = config.read_bytes()
            config.write_text(json.dumps({"enabled": False, "projects": []}))
            paused = await session.call_tool("read_file", {"project": "fixture", "path": "README.md"})
            assert paused.isError
            config.write_bytes(original)
            resumed = await session.call_tool("read_file", {"project": "fixture", "path": "README.md"})
            assert not resumed.isError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    args = parser.parse_args()
    app = args.app.resolve()
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    runtime = app / "Contents/Resources/Runtime"
    manifest = json.loads((app / "Contents/Resources/runtime-manifest.json").read_text())
    for relative, expected in manifest["files"].items():
        assert hashlib.sha256((runtime / relative).read_bytes()).hexdigest() == expected, relative
    for path in app.rglob("*"):
        if path.is_symlink():
            assert path.resolve().is_relative_to(app), (path, "external symlink")
        if not path.is_file() or path.is_symlink():
            continue
        assert str(Path.home()).encode() not in path.read_bytes(), (path, "embedded build-user home path")
        kind = subprocess.check_output(["/usr/bin/file", "-b", str(path)], text=True)
        if kind.startswith("Mach-O"):
            output = subprocess.check_output(["/usr/bin/otool", "-L", str(path)], text=True)
            commands = subprocess.check_output(["/usr/bin/otool", "-l", str(path)], text=True)
            minimums = re.findall(r"cmd LC_BUILD_VERSION\s+.*?minos (\d+(?:\.\d+)*)", commands, re.S)
            minimums += re.findall(r"cmd LC_VERSION_MIN_MACOSX\s+.*?version (\d+(?:\.\d+)*)", commands, re.S)
            assert all(tuple(map(int, version.split(".")[:2])) <= (14, 0) for version in minimums), (path, minimums)
            for line in output.splitlines()[1:]:
                dependency = line.strip().split(" (", 1)[0]
                assert dependency.startswith(("/usr/lib/", "/System/Library/", "@")), (path, dependency)
    provider = manifest["provider"]
    from PyInstaller.archive.readers import CArchiveReader
    modules = CArchiveReader(str(runtime / "LocalFoldersAgent")).open_embedded_archive("PYZ.pyz").toc
    other = "gemini" if provider == "chatgpt" else "chatgpt"
    assert not any(name == "local_folders." + other or name.startswith("local_folders." + other + ".") for name in modules)
    if provider == "gemini":
        assert not (runtime / "bin/tunnel-client").exists()
        assert not any(name.split(".")[0] in {"mcp", "pydantic", "anyio", "httpx", "cryptography"} for name in modules)
    env = {"PATH": "/nonexistent", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"}
    agent = runtime / "LocalFoldersAgent"
    with tempfile.TemporaryDirectory(prefix="local-folders-check-") as temporary:
        base = Path(temporary)
        data = base / "settings"
        reply = subprocess.run([str(agent), "snapshot", "--data-dir", str(data)], capture_output=True, text=True, env=env, timeout=30, check=True)
        snapshot = json.loads(reply.stdout)
        assert snapshot["ok"] and snapshot["projects"] == []
        if provider == "chatgpt":
            assert snapshot["connection_settings"] == {"tunnel_id": "", "key_configured": False, "configured": False}
            assert "gemini" not in snapshot
        else:
            assert "connection_settings" not in snapshot and "chatgpt_setup" not in snapshot
            assert not snapshot["gemini"]["enabled"]
        project = base / "fixture"
        project.mkdir()
        (project / "README.md").write_text("hello\n")
        (project / "sample.py").write_text("def sample():\n    return 'hello'\n")
        (project / "requirements.txt").write_text("example-package\n")
        git = runtime / "vendor/git/bin/git"
        git_env = {**env, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                   "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                   "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        for command in (["init", "-q"], ["add", "."], ["-c", "core.hooksPath=" + os.devnull, "commit", "-qm", "Fixture"]):
            subprocess.run([str(git), *command], cwd=project, env=git_env, capture_output=True, check=True)
        marker = secrets.token_hex(12)
        (project / "README.md").write_text("hello " + marker + "\n")
        config = base / "projects.json"
        config.write_text(json.dumps({"projects": [{"id": "fixture", "name": "Fixture", "root": str(project)}]}))
        config.chmod(0o600)
        if provider == "chatgpt":
            asyncio.run(check_service(agent, config, marker))
        else:
            # Simulate the native install into this app's own data directory.
            import shutil
            installed = data / "Engines" / manifest["payload_id"]
            installed.parent.mkdir(mode=0o700)
            shutil.copytree(runtime, installed, symlinks=True)
            payload = json.dumps({"revision": snapshot["revision"], "projects": json.loads(config.read_text())["projects"]})
            prepared = subprocess.run([str(installed / "LocalFoldersAgent"), "save-and-start", "--data-dir", str(data)], input=payload, capture_output=True, text=True, env=env, timeout=50, check=True)
            gemini = json.loads(prepared.stdout)["gemini"]
            assert gemini["enabled"]
            assert not list(data.rglob("runtime-key")) and not list(data.rglob("tunnel-client"))
            asyncio.run(check_service(data / "Start.command", data / "permissions.json", marker, launcher=True))

    print("Bundle passed: signature, payload hashes, native dependencies, empty first launch, 13 frozen MCP tools, provider isolation, pause/resume in open sessions, path denial; no Python or Git on PATH.")


if __name__ == "__main__":
    main()
