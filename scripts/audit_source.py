#!/usr/bin/env python3
"""Fail before upload if source contains credentials or machine-specific deployment data."""
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "credential": re.compile(r"(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "real tunnel": re.compile(r"tunnel_[a-fA-F0-9]{32}"),
    "account identifier": re.compile(r"(?:org-|proj_|plugin_asdk_app_)[A-Za-z0-9]{16,}"),
    "private chat": re.compile(r"chatgpt\.com/c/[a-fA-F0-9-]{20,}"),
    "machine path": re.compile(r"/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
}
FORBIDDEN = {".env", ".env.local", "runtime-key", "connection.json", "projects.json", "permissions.json", "Start.command", "deployment-status.json", "diagnostic-report.json", "AGENT_HANDOFF.md"}


def main():
    raw = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT)
    paths = sorted(set(x.decode() for x in raw.split(b"\0") if x))
    issues = []
    for relative in paths:
        path = ROOT / relative
        if not path.is_file():
            continue
        if "changes" in path.parts or path.name in FORBIDDEN or path.suffix in {".log", ".pem", ".key", ".p12", ".pfx"}:
            issues.append((relative, "private runtime file"))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            issues.append((relative, "unexpected binary"))
            continue
        for label, pattern in PATTERNS.items():
            if pattern.search(text):
                issues.append((relative, label))
    if issues:
        for relative, label in issues:
            print(f"FAIL {relative}: {label}")
        raise SystemExit(1)
    print(f"Source audit passed: {len(paths)} files; no deployment credentials, account IDs, private chat URLs or machine paths.")


if __name__ == "__main__":
    main()
