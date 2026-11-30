"""Local policy and single-use approvals shared by ChatGPT sessions and the Mac UI."""
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

from ..reader import Denied
from ..storage import atomic_write, read_private
from .edit_files import authorized_root, commit, directory_fd, folded, identity, may_auto_approve, open_target, plan

DEFAULT_MODE = "ask"
MODES = (DEFAULT_MODE, "auto", "full")
PENDING_SECONDS = 30 * 60
RECEIPT_SECONDS = 24 * 60 * 60
MAX_PENDING = 32
MAX_RECEIPTS = 512
ID_FORMAT = re.compile(r"[a-zA-Z0-9_-]{8,80}\Z")
MESSAGES = {
    "pending": "请在 Mac 的「ChatGPT 文件夹设置」打开待批准的修改。批准后会直接保存，再用 get_change_status 查询结果。",
    "applied": "修改已保存。",
    "rejected": "你已拒绝这次修改。",
    "expired": "这次请求已过期。需要修改时，请重新读取并提交新请求。",
    "cancelled": "本机授权已变更，这次请求已取消。",
    "conflict": "文件、位置或访问权限已改变。请重新读取并发起新请求。",
    "unknown": "保存过程被中断或遇到系统错误。请先检查文件的实际内容。",
}


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if path.is_symlink() or not path.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Denied("修改记录需要当前用户独占的文件夹。")


class EditStore:
    def __init__(self, config):
        self.config = Path(config)
        self.root = self.config.parent
        self.directory = self.root / "changes"
        self.requests = self.directory / "requests"
        self.policy = self.directory / "policy.json"

    @contextmanager
    def locked(self):
        private_directory(self.root)
        private_directory(self.directory)
        private_directory(self.requests)
        fd = os.open(self.directory / "policy.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _configuration(self):
        raw = read_private(self.config)
        return json.loads(raw), hashlib.sha256(raw).hexdigest()

    def _policy(self, projects):
        try:
            state = json.loads(read_private(self.policy))
        except FileNotFoundError:
            return {"modes": {}, "revision": None, "roots": {}}
        if "modes" not in state:
            # Carry forward the 3.1 choice for the folders already registered.
            mode = state.pop("mode", None)
            if mode not in MODES:
                raise Denied("修改权限设置无效，请检查本机设置。")
            state["modes"] = {entry["id"]: {"root": entry["root"], "mode": mode} for entry in projects}
        state["modes"] = {
            entry["id"]: saved for entry in projects
            if (saved := state["modes"].get(entry["id"])) is not None and saved["root"] == entry["root"]
        }
        if any(saved["mode"] not in MODES for saved in state["modes"].values()):
            raise Denied("修改权限设置无效，请检查本机设置。")
        return state

    @staticmethod
    def _mode(state, project):
        return state["modes"].get(project, {}).get("mode", DEFAULT_MODE)

    def _path(self, request_id):
        if not isinstance(request_id, str) or not ID_FORMAT.fullmatch(request_id):
            raise Denied("request_id 需要 8–80 个字母、数字、短横线或下划线。")
        # Case-sensitive logical IDs even on a case-insensitive volume.
        return self.requests / (hashlib.sha256(request_id.encode()).hexdigest() + ".json")

    def _record(self, request_id):
        try:
            return json.loads(read_private(self._path(request_id), 2_000_000))
        except FileNotFoundError:
            raise Denied("没有这条修改记录，或记录已过期。") from None

    def _save(self, record):
        atomic_write(self._path(record["id"]), encode(record))

    def _finish(self, record, status):
        receipt = {k: record[k] for k in ("id", "fingerprint", "time")}
        receipt["status"] = status
        self._save(receipt)
        return self._result(receipt)

    @staticmethod
    def _result(record):
        status = record["status"]
        return {"request_id": record["id"], "status": status, "message": MESSAGES[status]}

    def _collect(self, *, cancel=False, project=None):
        # Called under the same lock as every policy change and file commit.
        pending, receipts = [], []
        now = time.time()
        for path in self.requests.glob("*.json"):
            record = json.loads(read_private(path, 2_000_000))
            status = record["status"]
            age = now - record["time"]
            if status == "pending":
                cancelled = cancel and (project is None or record["project"] == project)
                if cancelled or not 0 <= age < PENDING_SECONDS:
                    self._finish(record, "cancelled" if cancelled else "expired")
                else:
                    pending.append(record)
                    continue
            elif status == "applying":
                # A previous process died after starting a commit. Never replay it.
                self._finish(record, "unknown")
            if age > RECEIPT_SECONDS:
                path.unlink()
            else:
                receipts.append((record["time"], path))
        for _, path in sorted(receipts)[:-MAX_RECEIPTS]:
            path.unlink()
        return sorted(pending, key=lambda r: r["time"])

    def local_snapshot(self):
        with self.locked():
            data, revision = self._configuration()
            state = self._policy(data["projects"])
            pending = self._collect()
            return {"modes": {entry["id"]: self._mode(state, entry["id"]) for entry in data["projects"]},
                    "active": state["revision"] == revision, "writable_projects": list(state["roots"]),
                    "pending": [{k: r[k] for k in ("id", "folder", "path", "action")} for r in pending]}

    def set_mode(self, project, mode, previous, revision):
        if mode not in MODES:
            raise Denied("请选择有效的批准方式。")
        with self.locked():
            data, current_revision = self._configuration()
            entry = next((entry for entry in data["projects"] if entry["id"] == project), None)
            state = self._policy(data["projects"])
            if entry is None or current_revision != revision or self._mode(state, project) != previous:
                raise Denied("文件夹或权限设置已更改，请刷新后再试。")
            authorized_root(entry, self.root)
            if mode != previous:
                self._collect(cancel=True, project=project)
                state["modes"][project] = {"root": entry["root"], "mode": mode}
                atomic_write(self.policy, encode(state))

    def pause(self):
        with self.locked():
            data, _ = self._configuration()
            state = self._policy(data["projects"])
            state.update(revision=None, roots={})
            atomic_write(self.policy, encode(state))
            self._collect(cancel=True)

    def enable(self):
        with self.locked():
            data, revision = self._configuration()
            if data.get("enabled", True) is not True:
                raise Denied("文件夹访问已暂停。")
            roots = {}
            for entry in data["projects"]:
                try:
                    _, key = authorized_root(entry, self.root)
                except (OSError, ValueError):
                    # A read-only scope can legitimately contain protected items.
                    continue
                roots[entry["id"]] = key
            state = self._policy(data["projects"])
            if state["revision"] != revision or state["roots"] != roots:
                self._collect(cancel=True)
            state.update(revision=revision, roots=roots)
            atomic_write(self.policy, encode(state))

    def _scope(self, data, revision, project_id, path, state):
        if revision != state["revision"]:
            raise Denied("修改已暂停或文件夹设置已改变。请在 Mac 重新启用连接。")
        key = state["roots"].get(project_id)
        if not key:
            raise Denied("该文件夹未获本机修改授权。")
        if data.get("enabled", True) is not True:
            raise Denied("文件夹访问已暂停。")
        entry = next((p for p in data["projects"] if p["id"] == project_id), None)
        if entry is None:
            raise Denied("该文件夹已被移除。")
        project, current = authorized_root(entry, self.root)
        if current != key:
            raise Denied("所选文件夹已被替换。请在本机重新选择。")
        # A selected child folder cannot be edited through a broader parent grant.
        parent = tuple(map(folded, project.root.parts))
        target = parent + tuple(map(folded, path.split("/")))
        for other in data["projects"]:
            if other["id"] == project_id:
                continue
            child = tuple(map(folded, Path(other["root"]).parts))
            if child == parent and os.path.samefile(other["root"], project.root):
                raise Denied("同一个文件夹在列表中重复出现，请保留一个入口。")
            if len(child) > len(parent) and target[:len(child)] == child:
                raise Denied("该位置属于另一个已选文件夹。请用该文件夹的标识和相对路径提交。")
        return project, key

    def submit(self, request_id, project, path, action, expected_sha256="", old_text="", new_text=""):
        file = self._path(request_id)
        arguments = [project, path, action, expected_sha256, old_text, new_text]
        fingerprint = hashlib.sha256(encode(arguments)).hexdigest()
        with self.locked():
            pending = self._collect()
            data, revision = self._configuration()
            state = self._policy(data["projects"])
            scope, key = self._scope(data, revision, project, path, state)
            if file.exists():
                previous = self._record(request_id)
                if previous["fingerprint"] != fingerprint:
                    raise Denied("这个 request_id 已用于其他内容。请生成新的标识。")
                return self._result(previous)
            with open_target(scope, key, path) as target:
                change = plan(target, action, expected_sha256, old_text, new_text)
                mode = self._mode(state, project)
                automatic = mode == "full" or (mode == "auto" and may_auto_approve(path, target, change))
                record = {"id": request_id, "fingerprint": fingerprint, "time": time.time(), "status": "pending",
                          "project": project, "folder": str(scope.root), "path": path, "action": action,
                          "expected": expected_sha256, "old": old_text, "new": new_text, "signature": target.signature,
                          "review_token": secrets.token_hex(16)}
                if automatic:
                    return self._commit(record, scope, target, change, state)
                if len(pending) >= MAX_PENDING:
                    raise Denied("已有 32 条待批准修改，请先在 Mac 处理。")
                self._save(record)
                return self._result(record)

    def _commit(self, record, project, target, change, state):
        def verify_parent():
            # Check the live configuration, the root and the named parent again
            # after staging, immediately before the filesystem operation.
            data, revision = self._configuration()
            self._scope(data, revision, project.id, record["path"], state)
            parent = (project.root / record["path"]).parent
            with directory_fd(parent.parts[1:]) as fd:
                if identity(os.fstat(fd)) != identity(os.fstat(target.parent)):
                    raise Denied("文件的父目录已被替换。")

        self._save({**record, "status": "applying"})
        try:
            commit(target, change, verify_parent)
        except (FileNotFoundError, FileExistsError, Denied):
            return self._finish(record, "conflict")
        except OSError:
            return self._finish(record, "unknown")
        return self._finish(record, "applied")

    def status(self, request_id):
        with self.locked():
            self._collect()
            return self._result(self._record(request_id))

    def review(self, request_id, decision="preview", review_token=None):
        if decision not in ("preview", "approve", "reject"):
            raise Denied("未知的本机审批动作。")
        with self.locked():
            self._collect()
            record = self._record(request_id)
            if record["status"] != "pending":
                return self._result(record)
            if decision != "preview" and record["review_token"] != review_token:
                raise Denied("请重新打开这条修改，核对内容后再决定。")
            if decision == "reject":
                return self._finish(record, "rejected")
            data, revision = self._configuration()
            state = self._policy(data["projects"])
            with ExitStack() as held:
                try:
                    project, key = self._scope(data, revision, record["project"], record["path"], state)
                    target = held.enter_context(open_target(project, key, record["path"]))
                    if target.signature != record["signature"]:
                        raise Denied("文件内容或位置已改变。")
                    change = plan(target, record["action"], record["expected"], record["old"], record["new"])
                except (OSError, ValueError):
                    return self._finish(record, "conflict")
                if decision == "approve":
                    return self._commit(record, project, target, change, state)
                return {**self._result(record), "folder": record["folder"], "path": record["path"],
                        "action": record["action"], "line": change.line, "before": change.before, "after": change.after,
                        "review_token": record["review_token"]}
