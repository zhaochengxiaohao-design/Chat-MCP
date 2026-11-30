"""Gemini-only local settings, permissions, and stable launch command."""
import json
import os
from pathlib import Path
import shlex
import subprocess

from ..storage import FolderStore, ManagerError, atomic_write, read_private, redact


class Manager(FolderStore):
    support_directory = "GeminiLocalFolders"

    def __init__(self, data_dir=None, engine_dir=None):
        super().__init__(data_dir, engine_dir)
        self.permissions = self.root / "permissions.json"
        self.launcher = self.root / "Start.command"

    def state(self):
        data = json.loads(read_private(self.permissions)) if self.permissions.exists() else {}
        return {"prepared": self.launcher.is_file(), "enabled": data.get("enabled") is True,
                "directory": str(self.root), "command": shlex.join(["/bin/sh", str(self.launcher)]),
                "project_count": len(data.get("projects", []))}

    def sync(self, projects, *, enabled):
        atomic_write(self.permissions, (json.dumps({"enabled": enabled, "projects": projects}, ensure_ascii=False, indent=2) + "\n").encode())

    def preflight(self, agent):
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "Local setup check", "version": "1"}}}
        result = subprocess.run([str(agent), "serve", "--config", str(self.permissions)],
                                input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=40,
                                env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home())})
        try:
            response = json.loads(result.stdout)
            valid = response["id"] == 1 and response["result"]["protocolVersion"] == "2025-06-18"
        except (ValueError, KeyError, TypeError):
            valid = False
        if result.returncode or not valid:
            raise ManagerError("Gemini 组件启动检查未通过，读取保持暂停。请重新下载完整程序。")

    def start(self):
        projects = self.normalize(self.load()[0]["projects"])
        if not projects:
            raise ManagerError("请先添加并保存至少一个文件夹。")
        self.stop()
        agent = self.engine / "LocalFoldersAgent"
        if not agent.is_file() or not (self.engine / "_internal").is_dir():
            raise ManagerError("Gemini 运行组件缺失，请重新下载完整程序。")
        # The native app has installed this public runtime in this app's own
        # Engines directory. No second copy or other application's data is used.
        self.preflight(agent)
        command = shlex.join([str(agent), "serve", "--config", str(self.permissions)])
        atomic_write(self.launcher, ("#!/bin/sh\n# Generated locally; contains no credentials.\nexec " + command + "\n").encode())
        self.launcher.chmod(0o700)
        self.sync(projects, enabled=True)

    def stop(self):
        self.sync([], enabled=False)

    def snapshot(self):
        data, revision = self.load()
        return {"ok": True, "projects": data["projects"], "revision": revision, "gemini": self.state()}

    def apply(self, payload, connect=False):
        projects, revision = self.validated_save(payload)
        was_enabled = self.state()["enabled"]
        self.stop()
        if self.load()[1] != revision:
            raise ManagerError("设置已被其他程序修改，请重新读取。")
        self.write_projects(projects)
        if projects and (was_enabled or connect):
            try:
                self.start()
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                return "文件夹已保存，Gemini 读取仍暂停：" + redact(error)
        return None
