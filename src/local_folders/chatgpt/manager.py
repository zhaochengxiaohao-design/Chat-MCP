"""ChatGPT-only local controller; never exposed over MCP."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

from ..storage import FolderStore, ManagerError, atomic_write, read_private, redact
from .edits import EditStore

ALIAS = "chatgpt-local-folders"
TUNNEL_PATTERN = re.compile(r"tunnel_[0-9a-fA-F]{32}\Z")
KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{16,}\Z")


class Manager(FolderStore):
    support_directory = "ChatGPTLocalFolders"

    def __init__(self, data_dir=None, engine_dir=None):
        super().__init__(data_dir, engine_dir)
        self.settings = self.root / "connection.json"
        self.key_file = self.root / "runtime-key"
        self.client = self.engine / "bin/tunnel-client"
        self.edits = EditStore(self.config)
        self.engine_marker = self.runtime / "connected-engine"
        with self.locked():
            if not self.settings.exists():
                atomic_write(self.settings, b'{}\n')

    def connection_settings(self):
        data = json.loads(read_private(self.settings, 16384))
        if not isinstance(data, dict):
            raise ManagerError("连接设置格式不正确。")
        return data

    def runtime_key(self):
        try:
            key = read_private(self.key_file, 8192).decode().strip()
        except FileNotFoundError:
            raise ManagerError("请先打开“连接设置”，填写运行密钥。") from None
        if not KEY_PATTERN.fullmatch(key):
            raise ManagerError("运行密钥格式不正确，请在连接设置中重新填写。")
        return key

    def environment(self):
        # Do not inherit execution-session proxies, Python paths or API keys.
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()),
               "LANG": "en_US.UTF-8", "TMPDIR": tempfile.gettempdir(),
               "NO_PROXY": "localhost,127.0.0.1,::1"}
        if sys.platform == "darwin":
            output = subprocess.run(["/usr/sbin/scutil", "--proxy"], capture_output=True, text=True, timeout=5).stdout
            for protocol in ("HTTP", "HTTPS"):
                enabled = re.search(r"(?m)^\s*" + protocol + r"Enable\s*:\s*1\s*$", output)
                host = re.search(r"(?m)^\s*" + protocol + r"Proxy\s*:\s*(\S+)\s*$", output)
                port = re.search(r"(?m)^\s*" + protocol + r"Port\s*:\s*(\d+)\s*$", output)
                if enabled and host and port:
                    env[protocol + "_PROXY"] = "http://" + host.group(1) + ":" + port.group(1)
        return env

    def client_json(self, arguments, *, env=None, timeout=12):
        if not self.client.is_file():
            raise ManagerError("程序内的连接组件缺失，请重新下载完整程序。")
        process = subprocess.run([str(self.client), *arguments, "--json"], cwd=self.root,
                                 env=env if env is not None else self.environment(),
                                 capture_output=True, text=True, timeout=timeout)
        try:
            data = json.loads(process.stdout)
        except json.JSONDecodeError:
            data = {}
        return process.returncode, data, redact(process.stderr[-2000:])

    def managed(self):
        code, listing, error = self.client_json(["runtimes", "list"])
        if code or not isinstance(listing.get("aliases"), list):
            raise ManagerError("无法确认后台连接登记，文件夹设置没有更改。" + error)
        if not any(isinstance(item, dict) and item.get("alias") == ALIAS for item in listing["aliases"]):
            state_root = listing.get("state_root")
            if isinstance(state_root, str):
                health = self.health(Path(state_root) / "health" / (ALIAS + ".url"))
                if health and health.get("healthz", {}).get("ok"):
                    raise ManagerError("连接登记缺失，但仍有活动连接。请先检查，设置没有更改。")
            return {"process_running": False}
        code, data, error = self.client_json(["runtimes", "status", ALIAS])
        if code or not isinstance(data.get("process_running"), bool):
            raise ManagerError("无法确认后台连接状态，设置没有更改。" + error)
        if data.get("process_running") and (
            data.get("tunnel_id") != self.connection_settings().get("tunnel_id")
            or Path(data.get("profile_path", "")) != self.runtime / (ALIAS + ".yaml")
        ):
            raise ManagerError("同名连接属于其他设置，程序没有结束它。")
        return data

    def health(self, url_file):
        if not url_file or not Path(url_file).is_file():
            return None
        _, data, _ = self.client_json(["health", "--url-file", str(url_file), "--require-control-plane-poll"])
        return data

    def connection(self):
        data = self.managed()
        running = data.get("process_running", False)
        health = (self.health(data.get("health_url_file")) if running else {}) or {}
        poll = health.get("control_plane_poll", {})
        timestamp = poll.get("value", 0)
        polling = bool(poll.get("ok") and isinstance(timestamp, (int, float)) and 0 <= time.time() - timestamp <= 90)
        return {"known": True, "running": running, "connected": bool(running and health.get("result") == "ok" and polling),
                "mode": "managed" if running else "stopped", "live": bool(health.get("healthz", {}).get("ok")),
                "ready": bool(health.get("readyz", {}).get("ok")), "polling": polling,
                "pid": data.get("process", {}).get("pid")}

    def snapshot(self):
        data, revision = self.load()
        settings = self.connection_settings()
        try:
            self.runtime_key()
            has_key = True
        except (OSError, ValueError, UnicodeError):
            has_key = False
        result = {"ok": True, "projects": data["projects"], "revision": revision,
                  "connection_settings": {"tunnel_id": settings.get("tunnel_id", ""), "key_configured": has_key,
                                          "configured": bool(has_key and TUNNEL_PATTERN.fullmatch(settings.get("tunnel_id", "")))},
                  "chatgpt_setup": {"known": True, "plugin_created": settings.get("plugin_created") is True,
                                    "verified": settings.get("verified") is True}}
        try:
            result["edits"] = self.edits.local_snapshot()
        except (OSError, ValueError) as error:
            result["edits"] = {"mode": "ask", "active": False, "pending": []}
            result["message"] = "无法读取修改权限，请检查本机修改记录：" + redact(error)
        try:
            result["connection"] = self.connection()
            result["edits"]["needs_restart"] = result["connection"]["running"] and not self.current_engine()
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            result["connection"] = {"known": False, "running": False, "connected": False, "mode": "unknown",
                                    "live": False, "ready": False, "polling": False, "pid": None}
            result["message"] = "文件夹设置已读取，但连接状态无法确认：" + redact(error)
        return result

    def current_engine(self):
        try:
            return read_private(self.engine_marker, 8192).decode() == str(self.engine)
        except FileNotFoundError:
            return False

    def stop(self):
        try:
            self.edits.pause()
        finally:
            self.stop_tunnel()

    def stop_tunnel(self):
        if self.managed().get("process_running"):
            code, _, error = self.client_json(["runtimes", "stop", ALIAS], timeout=20)
            if code or self.managed().get("process_running"):
                raise ManagerError("后台连接未能停止，文件夹设置没有更改。" + error)

    def start(self):
        if not self.normalize(self.load()[0]["projects"]):
            raise ManagerError("请先添加并保存至少一个文件夹。")
        tunnel_id = self.connection_settings().get("tunnel_id", "")
        if not TUNNEL_PATTERN.fullmatch(tunnel_id):
            raise ManagerError("请先打开“连接设置”，填写 Tunnel ID 和运行密钥。")
        key = self.runtime_key()
        if self.connection()["running"] and self.current_engine():
            self.edits.enable()
            return
        self.stop()
        env = self.environment()
        env["CONTROL_PLANE_API_KEY"] = key
        command = shlex.join([str(self.engine / "LocalFoldersAgent"), "serve", "--config", str(self.config)])
        code, _, error = self.client_json([
            "runtimes", "connect", "--alias", ALIAS, "--tunnel-id", tunnel_id,
            "--profile", ALIAS, "--profile-dir", str(self.runtime),
            "--runtime-api-key", "env:CONTROL_PLANE_API_KEY", "--mcp-command", command,
        ], env=env, timeout=55)
        if code:
            raise ManagerError("文件夹已保存，但连接尚未完成。" + error)
        atomic_write(self.engine_marker, str(self.engine).encode())
        self.edits.enable()

    def apply(self, payload, connect=False):
        projects, revision = self.validated_save(payload)
        was_running = self.connection()["running"]
        self.stop()
        if self.load()[1] != revision:
            raise ManagerError("停止连接期间设置被其他程序修改，请重新读取。")
        self.write_projects(projects)
        if projects and (was_running or connect):
            try:
                self.start()
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                return "文件夹已保存，但连接尚未完成：" + redact(error)
        return None

    def configure(self, payload):
        if not isinstance(payload, dict):
            raise ManagerError("连接设置请求无效。")
        ident, key = payload.get("tunnel_id", ""), payload.get("runtime_key", "")
        if not isinstance(ident, str) or not isinstance(key, str):
            raise ManagerError("连接信息需要是文字。")
        ident, key = ident.strip(), key.strip()
        if not TUNNEL_PATTERN.fullmatch(ident):
            raise ManagerError("Tunnel ID 格式不正确，请复制完整的 tunnel_ 开头标识。")
        previous = self.connection_settings()
        if not key:
            if previous.get("tunnel_id") != ident:
                raise ManagerError("更换 Tunnel ID 时请填写对应的新运行密钥。")
            self.runtime_key()
        elif not KEY_PATTERN.fullmatch(key):
            raise ManagerError("运行密钥格式不正确，请复制完整密钥。")
        self.stop()
        if key:
            atomic_write(self.key_file, (key + "\n").encode())
        settings = {"tunnel_id": ident,
                    "plugin_created": previous.get("plugin_created") is True and previous.get("tunnel_id") == ident,
                    "verified": previous.get("verified") is True and previous.get("tunnel_id") == ident}
        atomic_write(self.settings, (json.dumps(settings, indent=2) + "\n").encode())
