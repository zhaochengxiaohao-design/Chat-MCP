"""Provider-neutral folder storage, permissions, and revision checks."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from . import reader



class ManagerError(ValueError):
    pass


def redact(text):
    """Mask credentials in error text with the same rules as the read service."""
    return reader.redact(str(text))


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


class FolderStore:
    support_directory = "LocalFolders"

    def __init__(self, data_dir=None, engine_dir=None):
        default = Path.home() / "Library/Application Support" / self.support_directory
        self.root = Path(data_dir) if data_dir else default
        if not self.root.is_absolute() or self.root.is_symlink():
            raise ManagerError("应用数据位置无效。")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise ManagerError("应用数据文件夹需要仅允许当前用户访问。")
        self.config = self.root / "projects.json"
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700, exist_ok=True)
        if self.runtime.is_symlink():
            raise ManagerError("运行目录不能是符号链接。")
        self.engine = Path(engine_dir) if engine_dir else Path(sys.executable).resolve().parent
        with self.locked():
            if not self.config.exists():
                atomic_write(self.config, b'{"projects": []}\n')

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
            protected = [self.root.resolve()] + [
                (Path.home() / "Library/Application Support" / name).resolve()
                for name in ("ChatGPTLocalFolders", "GeminiLocalFolders")
            ]
            if any(path == item or item in path.parents or path in item.parents for item in protected):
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

    def validated_save(self, payload):
        if not isinstance(payload, dict):
            raise ManagerError("保存请求格式不正确。")
        _, revision = self.load()
        if payload.get("revision") != revision:
            raise ManagerError("设置已被其他程序修改。请放弃更改并重新读取。")
        return self.normalize(payload.get("projects")), revision

    def write_projects(self, projects):
        atomic_write(self.config, (json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n").encode())
