"""One bounded, version-checked text change inside an explicitly selected root."""
from contextlib import contextmanager
import codecs
import ctypes
from dataclasses import dataclass
import fnmatch
import hashlib
import os
from pathlib import Path
import secrets
import stat
import sys
import unicodedata

from ..reader import CHATGPT_MESSAGE, READ_FILE, Denied, Project, SKIP_DIRS, json_string_bytes, redact, safe_parts

# The file on disk can be paged. One request must fit in the tunnel after JSON encoding.
FILE_LIMIT = READ_FILE
SPAN_LIMIT = CHATGPT_MESSAGE
SPAN_OVERHEAD = 8192
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
STALE = "文件或其所在文件夹已改变。请重新读取文件，再发起新的请求。"


def identity(info):
    return [info.st_dev, info.st_ino]


def safe_text(text, limit):
    if (len(text.encode()) > limit or any(
            (unicodedata.category(ch) == "Cc" and ch not in "\r\n\t") or
            ch in "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
            for ch in text)):
        if limit == FILE_LIMIT:
            raise Denied("文件超过 27.2 MiB，或含有不可显示的控制字符。")
        raise Denied("原文或新文超过单次允许大小，或含有不可显示的控制字符。")
    if redact(text) != text or "[REDACTED" in text:
        raise Denied("检测到凭据或脱敏占位符，请在本机编辑此文件。")


def folded(text):
    return unicodedata.normalize("NFD", text).casefold()


def permitted_path(project, path):
    parts = safe_parts(path)
    if len(path.encode()) > 1024 or any(not p.isprintable() for p in parts):
        raise Denied("文件名过长或含有不可显示字符。")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    for prefix in prefixes:
        if not project.permitted(prefix, directory=prefix != path):
            raise Denied("这个位置已被文件夹的访问规则排除。")
        if any(fnmatch.fnmatchcase(name, folded(pattern)) for pattern in project.exclude
               for name in (folded(prefix), folded(prefix) + "/")):
            raise Denied("这个位置已被文件夹的排除规则保护。")
    if any(part.lower().endswith(".app") for part in parts):
        raise Denied("应用包内的文件受保护。")
    return parts


@contextmanager
def directory_fd(parts):
    fd = os.open("/", DIR_FLAGS)
    try:
        for part in parts:
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def authorized_root(entry, private_root):
    """Pin the folder selected on this Mac, including its filesystem identity."""
    path = Path(entry["root"])
    if not path.is_absolute() or path != path.resolve(strict=True):
        raise Denied("文件夹位置已改变，请在本机重新选择。")
    project = Project(entry, private_root)
    support = Path.home() / "Library/Application Support"
    protected = [private_root, *(support / n for n in ("ChatGPTLocalFolders", "GeminiLocalFolders", "tunnel-client"))]
    # samefile also covers case-insensitive aliases of a protected directory.
    for candidate in protected:
        if candidate.exists() and any(os.path.samefile(p, candidate) for p in [path, *path.parents]):
            raise Denied("程序和隧道的私有设置受保护。")
        if candidate.exists() and any(os.path.samefile(p, path) for p in candidate.parents if p.exists()):
            raise Denied("这个文件夹包含程序的私有设置。")
    if any(p.startswith(".") or p.lower() in SKIP_DIRS or p.lower().endswith(".app") for p in path.parts):
        raise Denied("隐藏目录、运行依赖与应用包受保护。")
    with directory_fd(path.parts[1:]) as fd:
        key = identity(os.fstat(fd))
    return project, key


def stamp(info):
    return [*identity(info), info.st_ctime_ns, info.st_mtime_ns, info.st_size, info.st_mode]


@dataclass
class Target:
    parent: int
    name: str
    fd: int | None
    original: bytes | None
    signature: list

    @property
    def text(self):
        return (self.original or b"").decode("utf-8-sig")

    def check_entry(self):
        try:
            current = os.stat(self.name, dir_fd=self.parent, follow_symlinks=False)
        except FileNotFoundError:
            if self.fd is None:
                return
        else:
            if self.fd is not None and current.st_nlink == 1 and stamp(current) == self.signature[2:]:
                return
        raise Denied(STALE)


@contextmanager
def open_target(project, root_identity, path):
    parts = permitted_path(project, path)
    with directory_fd(project.root.parts[1:]) as root:
        if identity(os.fstat(root)) != root_identity:
            raise Denied(STALE)
        parent = os.dup(root)
        fd = None
        try:
            for part in parts[:-1]:
                child = os.open(part, DIR_FLAGS, dir_fd=parent)
                os.close(parent)
                parent = child
            base = identity(os.fstat(parent))
            try:
                named = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                yield Target(parent, parts[-1], None, None, base)
                return
            if not stat.S_ISREG(named.st_mode) or named.st_nlink != 1:
                raise Denied("只支持普通文件，不能通过链接或特殊文件写入。")
            if not named.st_mode & 0o222:
                raise Denied("文件是只读的，请检查本机权限。")
            fd = os.open(parts[-1], os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            info = os.fstat(fd)
            if (identity(named) != identity(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > FILE_LIMIT
                    or info.st_uid != os.getuid() or info.st_mode & (stat.S_ISUID | stat.S_ISGID)
                    or not info.st_mode & 0o222):
                raise Denied("只支持当前用户拥有的可写普通文本文件，最大 27.2 MiB。")
            with os.fdopen(os.dup(fd), "rb") as source:
                raw = source.read(FILE_LIMIT + 1)
            if len(raw) > FILE_LIMIT:
                raise Denied(STALE)
            target = Target(parent, parts[-1], fd, raw, base + stamp(info))
            safe_text(target.text, FILE_LIMIT)
            target.check_entry()
            yield target
        finally:
            if fd is not None:
                os.close(fd)
            os.close(parent)


@dataclass
class Change:
    before: str
    after: str
    line: int
    output: bytes | None


def plan(target, action, expected, old, new):
    """The local reviewer sees exactly the span used to produce the new bytes."""
    safe_text(old, SPAN_LIMIT)
    safe_text(new, SPAN_LIMIT)
    if json_string_bytes(old) + json_string_bytes(new) + SPAN_OVERHEAD > SPAN_LIMIT:
        raise Denied("原文与新文编码后超过隧道上限的 85%。")
    current = target.text
    if action == "create":
        if target.fd is not None or expected or old:
            raise Denied("新建只适用于尚不存在的文件，旧文字和版本应留空。")
        return Change("", new, 1, new.encode())
    if target.fd is None or hashlib.sha256(current.encode()).hexdigest() != expected:
        raise Denied("文件版本不匹配。请先 read_file 并使用返回的 sha256。")
    if action == "delete":
        if old or new:
            raise Denied("删除文件时只需路径和当前版本。")
        return Change(current, "", 1, None)
    if action != "replace" or not old:
        raise Denied("替换需要一段非空、在文件中只出现一次的原文。")
    if "\r\n" in current and "\n" not in current.replace("\r\n", ""):
        old = old.replace("\r\n", "\n").replace("\n", "\r\n")
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    pos = current.find(old)
    if pos < 0 or current.find(old, pos + 1) >= 0 or old == new:
        raise Denied("原文须唯一且新旧内容须有差异。请重新读取并提供更完整的上下文。")
    after = current[:pos] + new + current[pos + len(old):]
    safe_text(after, FILE_LIMIT)
    bom = codecs.BOM_UTF8 if target.original.startswith(codecs.BOM_UTF8) else b""
    output = bom + after.encode()
    if len(output) > FILE_LIMIT:
        raise Denied("修改后的文件超过 27.2 MiB。")
    return Change(old, new, current.count("\n", 0, pos) + 1, output)


def may_auto_approve(path, target, change):
    name = Path(path).name.casefold()
    # Positive document types. Instruction files and build/dependency manifests
    # with document extensions still require the operator's review.
    if (Path(name).suffix not in {".md", ".rst", ".txt"} or name in {
            "agents.md", "agent.md", "claude.md", "gemini.md", "cmakelists.txt", "copilot-instructions.md"}
            or name.startswith(("requirements", "constraints"))):
        return False
    if target.fd is not None and os.fstat(target.fd).st_mode & 0o111:
        return False
    if change.output is None:
        return False
    document = change.output.decode("utf-8-sig").strip()
    if not document or document.startswith("#!"):
        return False
    if target.original and len(change.output) * 2 < len(target.original):
        return False
    return (len(change.before.encode()) + len(change.after.encode()) <= 4096
            and len(change.before.splitlines()) + len(change.after.splitlines()) <= 32)


def copy_metadata(source, destination):
    if sys.platform == "darwin":
        # copyfile.h: COPYFILE_STAT | COPYFILE_ACL | COPYFILE_XATTR.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.fcopyfile(source, destination, None, 7) != 0:
            raise OSError(ctypes.get_errno(), "无法保留文件属性")
    else:
        info = os.fstat(source)
        os.fchown(destination, info.st_uid, info.st_gid)
        os.fchmod(destination, stat.S_IMODE(info.st_mode))
        for key in os.listxattr(source):
            os.setxattr(destination, key, os.getxattr(source, key))
    os.utime(destination, None)


def commit(target, change, verify_parent):
    # Stage first. Every failure prior to the final rename/unlink leaves the
    # original bytes intact. A create never replaces a racing existing entry.
    if change.output is None:
        verify_parent()
        target.check_entry()
        os.unlink(target.name, dir_fd=target.parent)
        return
    temporary = ".chat-mcp-" + secrets.token_hex(16)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=target.parent)
    try:
        with os.fdopen(fd, "wb") as staging:
            staging.write(change.output)
            staging.flush()
            if target.fd is not None:
                copy_metadata(target.fd, fd)
            os.fsync(fd)
            verify_parent()
            target.check_entry()
            if target.fd is None:
                os.link(temporary, target.name, src_dir_fd=target.parent, dst_dir_fd=target.parent, follow_symlinks=False)
            else:
                os.replace(temporary, target.name, src_dir_fd=target.parent, dst_dir_fd=target.parent)
    finally:
        try:
            os.unlink(temporary, dir_fd=target.parent)
        except FileNotFoundError:
            pass
