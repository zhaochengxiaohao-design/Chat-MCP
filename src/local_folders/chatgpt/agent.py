"""Frozen CLI shared by the native app and its private stdio service."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from local_folders.chatgpt.manager import Manager
from local_folders.storage import ManagerError, redact


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["snapshot", "apply", "save-and-start", "configure", "start", "stop", "serve"])
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.action == "serve":
        if args.config is None:
            parser.error("serve requires --config")
        from local_folders import reader
        if getattr(sys, "frozen", False):
            reader.GIT_EXECUTABLE = str(Path(sys.executable).parent / "vendor/git/bin/git")
        from local_folders.chatgpt.mcp_server import run
        run(args.config)
        return 0
    try:
        manager = Manager(args.data_dir)
        warning = None
        if args.action != "snapshot":
            with manager.locked():
                if args.action in ("apply", "save-and-start", "configure"):
                    raw = sys.stdin.buffer.read(1_000_001)
                    if len(raw) > 1_000_000:
                        raise ManagerError("设置内容过大。")
                    payload = json.loads(raw)
                    if args.action == "configure":
                        manager.configure(payload)
                    else:
                        warning = manager.apply(payload, connect=args.action == "save-and-start")
                elif args.action == "start":
                    manager.start()
                else:
                    manager.stop()
        result = manager.snapshot()
        if warning:
            result["message"] = warning
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"ok": False, "message": redact(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
