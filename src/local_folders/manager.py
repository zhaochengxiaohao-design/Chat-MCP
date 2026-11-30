"""Local settings controller. It is never exposed as an MCP tool."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time

from . import reader

ALIAS = "chatgpt-local-folders"
TUNNEL_PATTERN = re.compile(r"tunnel_[0-9a-fA-F]{32}\Z")
KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{16,}\Z")


class ManagerError(ValueError):
    pass


def redact(text):
    return re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[REDACTED]", str(text))


def atomic_write(path, content):
    if path.is_symlink():
        raise ManagerError("设置文件不能是符号链接。")
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".saving-")
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_private(path, maximum=1_000_000):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_size > maximum or info.st_uid != os.getuid()
                or info.st_mode & 0o077):
            raise ManagerError("本机设置文件需要为当前用户独占的普通文件。")
        return source.read(maximum + 1)


class Manager:
    def __init__(self, data_dir=None, engine_dir=None):
        default = Path.home() / "Library/Application Support/ChatGPTLocalFolders"
        self.root = Path(data_dir) if data_dir else default
        if not self.root.is_absolute() or self.root.is_symlink():
            raise ManagerError("应用数据位置无效。")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise ManagerError("应用数据文件夹需要仅允许当前用户访问。")
        self.config = self.root / "projects.json"
        self.settings = self.root / "connection.json"
        self.key_file = self.root / "runtime-key"
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700, exist_ok=True)
        if self.runtime.is_symlink():
            raise ManagerError("运行目录不能是符号链接。")
        self.engine = Path(engine_dir) if engine_dir else Path(sys.executable).resolve().parent
        self.client = self.engine / "bin/tunnel-client"
        from .gemini import GeminiProfile
        self.gemini = GeminiProfile(self.root / "Gemini", self.engine)
        with self.locked():
            for path, default in ((self.config, {"projects": []}), (self.settings, {})):
                if not path.exists():
                    atomic_write(path, (json.dumps(default) + "\n").encode())

    @contextmanager
    def locked(self):
        fd = os.open(self.runtime / "manager.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        except BlockingIOError:
            raise ManagerError("另一个设置操作正在进行，请稍后再试。")
        finally:
            os.close(fd)

    def load(self):
        raw = read_private(self.config)
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
            raise ManagerError("文件夹设置格式不正确。")
        return data, hashlib.sha256(raw).hexdigest()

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

    def normalize(self, projects):
        if not isinstance(projects, list) or len(projects) > 50:
            raise ManagerError("最多可以选择 50 个文件夹。")
        ids, roots, result = set(), set(), []
        home = Path.home().resolve()
        for item in projects:
            if not isinstance(item, dict):
                raise ManagerError("每个文件夹都需要名称和完整位置。")
            ident, name, root = item.get("id"), item.get("name"), item.get("root")
            if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ident) or ident in ids:
                raise ManagerError("文件夹标识无效或重复。")
            if not isinstance(name, str) or not name.strip() or len(name) > 120:
                raise ManagerError("文件夹名称需要 1–120 个字符。")
            if not isinstance(root, str) or not Path(root).is_absolute() or "\0" in root:
                raise ManagerError("请选择文件夹，或填写完整的绝对路径。")
            path = Path(root).resolve(strict=True)
            if path == home or path in home.parents or path == Path(path.anchor):
                raise ManagerError("请选择具体文件夹，不能开放整块磁盘或整个用户目录。")
            if path == self.root.resolve() or self.root.resolve() in path.parents or path in self.root.resolve().parents:
                raise ManagerError("不能开放应用设置目录或包含该目录的文件夹。")
            if path in roots:
                raise ManagerError("同一个文件夹只能添加一次。")
            excludes = item.get("exclude", [])
            if not isinstance(excludes, list) or len(excludes) > 100 or not all(isinstance(x, str) and len(x) <= 1024 for x in excludes):
                raise ManagerError("排除规则格式不正确。")
            entry = {"id": ident, "name": name.strip(), "root": str(path), "exclude": excludes}
            reader.Project(entry, self.root)
            ids.add(ident)
            roots.add(path)
            result.append(entry)
        return result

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
        result["gemini"] = self.gemini.state()
        try:
            result["connection"] = self.connection()
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            result["connection"] = {"known": False, "running": False, "connected": False, "mode": "unknown",
                                    "live": False, "ready": False, "polling": False, "pid": None}
            result["message"] = "文件夹设置已读取，但连接状态无法确认：" + redact(error)
        return result

    def stop(self):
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
        if self.connection()["running"]:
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

    def apply(self, payload, connect=False, gemini_only=False):
        if not isinstance(payload, dict):
            raise ManagerError("保存请求格式不正确。")
        _, revision = self.load()
        if payload.get("revision") != revision:
            raise ManagerError("设置已被其他程序修改。请放弃更改并重新读取。")
        projects = self.normalize(payload.get("projects"))
        settings = self.connection_settings()
        has_chatgpt = bool(settings.get("tunnel_id"))
        was_running = self.connection()["running"] if not gemini_only or has_chatgpt else False
        if not gemini_only or has_chatgpt:
            self.stop()
        if self.load()[1] != revision:
            raise ManagerError("停止连接期间设置被其他程序修改，请重新读取。")
        gemini = self.gemini.state()
        if gemini["prepared"]:
            self.gemini.sync([], enabled=False)
        atomic_write(self.config, (json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n").encode())
        if gemini["prepared"]:
            self.gemini.sync(projects, enabled=gemini["enabled"] and bool(projects))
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
