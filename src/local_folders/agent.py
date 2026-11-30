"""Frozen CLI shared by the native app and its private stdio service."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from local_folders.manager import Manager, ManagerError, redact


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["snapshot", "apply", "save-and-start", "configure", "start", "stop", "serve", "serve-gemini", "save-gemini", "prepare-gemini", "pause-gemini"])
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.action in ("serve", "serve-gemini"):
        if args.config is None:
            parser.error("serve requires --config")
        from local_folders import reader
        if getattr(sys, "frozen", False):
            reader.GIT_EXECUTABLE = str(Path(sys.executable).parent / "vendor/git/bin/git")
        if args.action == "serve-gemini":
            # Gemini enforces a short handshake deadline. The stdlib adapter
            # shares exactly the same reader and live permission checks.
            from local_folders.live_service import LiveService
            reader.serve(LiveService(args.config))
        else:
            from local_folders.mcp_server import run
            run(args.config)
        return 0
    try:
        manager = Manager(args.data_dir)
        warning = None
        if args.action != "snapshot":
            with manager.locked():
                if args.action in ("apply", "save-and-start", "save-gemini", "configure"):
                    raw = sys.stdin.buffer.read(1_000_001)
                    if len(raw) > 1_000_000:
                        raise ManagerError("设置内容过大。")
                    payload = json.loads(raw)
                    if args.action == "configure":
                        manager.configure(payload)
                    else:
                        warning = manager.apply(payload, connect=args.action == "save-and-start", gemini_only=args.action == "save-gemini")
                        if args.action == "save-gemini":
                            manager.gemini.prepare(manager.normalize(manager.load()[0]["projects"]))
                elif args.action == "prepare-gemini":
                    manager.gemini.prepare(manager.normalize(manager.load()[0]["projects"]))
                elif args.action == "pause-gemini":
                    manager.gemini.sync([], enabled=False)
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
