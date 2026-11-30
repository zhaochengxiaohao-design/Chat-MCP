"""Secret-free, standalone local MCP export for the native Gemini app."""
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

from .manager import ManagerError, atomic_write, read_private


class GeminiProfile:
    def __init__(self, root, engine):
        self.root = Path(root)
        self.engine = Path(engine)
        self.config = self.root / "permissions.json"
        self.launcher = self.root / "Start.command"

    def state(self):
        data = json.loads(read_private(self.config)) if self.config.exists() else {}
        return {"prepared": self.launcher.is_file(), "enabled": data.get("enabled") is True,
                "directory": str(self.root), "command": shlex.join(["/bin/sh", str(self.launcher)]),
                "project_count": len(data.get("projects", []))}

    def sync(self, projects, *, enabled):
        if not self.root.exists():
            if not enabled:
                return
            raise ManagerError("请先准备 Gemini 连接。")
        if self.root.is_symlink():
            raise ManagerError("Gemini 连接目录不能是符号链接。")
        atomic_write(self.config, (json.dumps({"enabled": enabled, "projects": projects}, ensure_ascii=False, indent=2) + "\n").encode())

    def preflight(self, agent):
        # macOS may assess newly copied executables before their first launch.
        # Complete that launch locally before Gemini's short handshake deadline.
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "Local setup check", "version": "1"}}}
        result = subprocess.run([str(agent), "serve-gemini", "--config", str(self.config)],
                                input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=40,
                                env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home())})
        try:
            response = json.loads(result.stdout)
            valid = response["id"] == 1 and response["result"]["protocolVersion"] == "2025-06-18"
        except (ValueError, KeyError, TypeError):
            valid = False
        if result.returncode or not valid:
            raise ManagerError("Gemini 组件启动检查未通过，读取保持暂停。请重新下载完整程序。")

    def prepare(self, projects):
        self.root.mkdir(mode=0o700, exist_ok=True)
        if self.root.is_symlink():
            raise ManagerError("Gemini 连接目录不能是符号链接。")
        self.sync([], enabled=False)
        source = self.engine / "LocalFoldersAgent"
        if not source.is_file() or not (self.engine / "_internal").is_dir():
            raise ManagerError("Gemini 运行组件缺失，请重新下载完整程序。")
        # Only public runtime files are exported. Never copy connection.json,
        # runtime-key, the tunnel client, or any parent settings directory.
        ident = hashlib.sha256(str(self.engine.resolve()).encode()).hexdigest()
        engines = self.root / "engines"
        engines.mkdir(mode=0o700, exist_ok=True)
        if engines.is_symlink():
            raise ManagerError("Gemini 运行目录不能是符号链接。")
        target = engines / ident
        if not target.exists():
            temporary = Path(tempfile.mkdtemp(prefix=".install-", dir=engines))
            try:
                shutil.copy2(source, temporary / "LocalFoldersAgent")
                for name in ("_internal", "vendor"):
                    if (self.engine / name).is_dir():
                        shutil.copytree(self.engine / name, temporary / name, symlinks=True)
                temporary.rename(target)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
        if target.is_symlink():
            raise ManagerError("Gemini 运行组件不能是符号链接。")
        self.preflight(target / "LocalFoldersAgent")
        command = shlex.join([str(target / "LocalFoldersAgent"), "serve-gemini", "--config", str(self.config)])
        atomic_write(self.launcher, ("#!/bin/sh\n# Generated locally; contains no credentials.\nexec " + command + "\n").encode())
        self.launcher.chmod(0o700)
        self.sync(projects, enabled=bool(projects))
