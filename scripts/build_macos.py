#!/usr/bin/env python3
"""Build a private-data-free app with a frozen Python runtime and native tools."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {
    "chatgpt": {
        "name": "ChatGPT 文件夹设置",
        "bundle_id": "org.localfolders.ChatGPTLocalFolders",
        "version": "3.4.2",
        "build": "11",
        "support": "ChatGPTLocalFolders",
        "archive": "ChatGPT-Folders-macOS-arm64.zip",
        "guide": "SETUP.zh-CN.md",
    },
    "gemini": {
        "name": "Gemini 文件夹设置",
        "bundle_id": "org.localfolders.GeminiLocalFolders",
        "version": "3.2.2",
        "build": "10",
        "support": "GeminiLocalFolders",
        "archive": "Gemini-Folders-macOS-arm64.zip",
        "guide": "GEMINI.zh-CN.md",
    },
}
GIT_VERSION = "2.56.1"
GIT_SHA256 = "f0b0bf89264b9bd2e1c640363e7529643989da76281600473c50745cd34a607f"
GIT_URL = f"https://mirrors.edge.kernel.org/pub/software/scm/git/git-{GIT_VERSION}.tar.xz"


def run(args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native_file(path):
    return subprocess.check_output(["/usr/bin/file", "-b", str(path)], text=True).startswith("Mach-O")


def find_client(requested):
    path = Path(requested or shutil.which("tunnel-client") or "missing").resolve()
    if path.is_file() and not native_file(path):
        # Homebrew's bin entry is a wrapper with an absolute cellar path.
        candidate = path.parent.parent / "libexec/tunnel-client"
        if candidate.is_file():
            path = candidate
    if not path.is_file() or not native_file(path):
        raise RuntimeError("Pass --tunnel-client with the official native macOS arm64 binary.")
    return path


def git_source(work):
    archive = work / f"git-{GIT_VERSION}.tar.xz"
    if not archive.exists():
        with urllib.request.urlopen(GIT_URL, timeout=60) as response:
            archive.write_bytes(response.read(32 * 1024 * 1024))
    if sha256(archive) != GIT_SHA256:
        raise RuntimeError("Git source archive checksum mismatch")
    source = work / f"git-{GIT_VERSION}"
    if not source.is_dir():
        with tarfile.open(archive) as tar:
            tar.extractall(work, filter="data")
    env = os.environ.copy()
    env["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
    # Git otherwise defaults its install prefix to the build user's home.
    # Always let make validate changed flags, even for a cached source build.
    run(["/usr/bin/make", "-j8", "git", "prefix=/usr/local", "CC=/usr/bin/clang", "NO_GETTEXT=YesPlease",
         "NO_CURL=YesPlease", "NO_EXPAT=YesPlease", "NO_OPENSSL=YesPlease", "NO_PERL=YesPlease",
         "NO_PYTHON=YesPlease", "NO_TCLTK=YesPlease", "NO_RUST=YesPlease", "NO_INSTALL_HARDLINKS=YesPlease",
         "CFLAGS=-O2 -mmacosx-version-min=14.0 -ffile-prefix-map=" + str(source) + "=.",
         "LDFLAGS=-mmacosx-version-min=14.0"], cwd=source, env=env)
    return source, archive


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=PROVIDERS, required=True)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build")
    parser.add_argument("--tunnel-client", type=Path)
    args = parser.parse_args()
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise RuntimeError("Build on an Apple Silicon Mac with Xcode Command Line Tools.")
    output, work = args.output_dir.resolve(), args.work_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    provider = args.provider
    identity = PROVIDERS[provider]
    work = work / provider
    work.mkdir(exist_ok=True)
    client = find_client(args.tunnel_client) if provider == "chatgpt" else None
    source, archive = git_source(work.parent)
    freeze = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
              "--name", "LocalFoldersAgent", "--paths", ROOT / "src",
              "--exclude-module", "readline", "--exclude-module", "curses",
              "--exclude-module", "local_folders." + ("gemini" if provider == "chatgpt" else "chatgpt"),
              "--distpath", work / "frozen", "--workpath", work / "pyinstaller", "--specpath", work]
    if provider == "chatgpt":
        freeze += ["--collect-data", "mcp", "--collect-data", "jsonschema_specifications", "--copy-metadata", "mcp"]
    else:
        for module in ("mcp", "pydantic", "anyio", "httpx", "cryptography", "pkg_resources"):
            freeze += ["--exclude-module", module]
    run([*freeze, ROOT / "src/local_folders" / provider / "agent.py"], cwd=ROOT)
    app = output / (identity["name"] + ".app")
    if app.exists():
        raise RuntimeError("Output app already exists. Select a new output directory to preserve it.")
    contents = app / "Contents"
    resources = contents / "Resources"
    runtime = resources / "Runtime"
    (contents / "MacOS").mkdir(parents=True)
    resources.mkdir(parents=True)
    shutil.copytree(work / "frozen/LocalFoldersAgent", runtime, symlinks=True)
    if client:
        (runtime / "bin").mkdir()
        shutil.copy2(client, runtime / "bin/tunnel-client")
    (runtime / "vendor/git/bin").mkdir(parents=True)
    shutil.copy2(source / "git", runtime / "vendor/git/bin/git")
    notices = resources / "ThirdParty"
    notices.mkdir()
    shutil.copy2(archive, notices / archive.name)
    shutil.copy2(source / "COPYING", notices / "Git-COPYING")
    if client:
        client_license = next((p for p in (client.parent / "LICENSE", client.parent.parent / "LICENSE") if p.is_file()), None)
        if client_license is None:
            raise RuntimeError("Put the upstream LICENSE next to the downloaded tunnel-client binary.")
        shutil.copy2(client_license, notices / "tunnel-client-LICENSE")
        client_notice = client_license.parent / "NOTICE"
        if client_notice.is_file():
            shutil.copy2(client_notice, notices / "tunnel-client-NOTICE")
    packages = ["pyinstaller"]
    if provider == "chatgpt":
        packages += [line.split("==")[0] for line in (ROOT / "apps/chatgpt/requirements.txt").read_text().splitlines() if "==" in line]
    license_data = subprocess.check_output([sys.executable, "-m", "piplicenses", "--format=json", "--with-license-file", "--no-license-path", "--packages", *packages], text=True)
    (notices / "Python-packages.json").write_text(license_data)
    for candidate in [Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "lib/python3.13/LICENSE.txt"]:
        if candidate.is_file():
            shutil.copy2(candidate, notices / "Python-LICENSE.txt")
            break
    # Preserve notices for non-system native libraries when building with Conda.
    # Read only package/license metadata; never copy environment configuration.
    library_names = {p.name for p in (runtime / "_internal").glob("*.dylib")}
    package_notices = notices / "Native-libraries"
    for metadata in (Path(sys.base_prefix) / "conda-meta").glob("*.json"):
        record = json.loads(metadata.read_text())
        if not any(Path(name).name in library_names for name in record.get("files", [])):
            continue
        license_folder = Path(sys.base_prefix) / "pkgs" / metadata.stem / "info/licenses"
        if license_folder.is_dir():
            shutil.copytree(license_folder, package_notices / metadata.stem)
    shutil.copy2(ROOT / "LICENSE", resources / "LICENSE")
    shutil.copy2(ROOT / "docs" / identity["guide"], resources / "使用说明.md")
    (notices / "Git-build.txt").write_text("Git " + GIT_VERSION + "\nSource: " + GIT_URL + "\nSHA256: " + GIT_SHA256 + "\nComplete corresponding source is included in this folder. Build flags and steps: scripts/build_macos.py in this project.\nNetwork transports, gettext, Perl, Python and Tcl/Tk helpers are disabled. The app invokes only read-only built-in commands.\n")
    # Re-sign every native component before calculating the installed payload ID.
    binaries = [p for p in runtime.rglob("*") if p.is_file() and not p.is_symlink() and native_file(p)]
    for binary in binaries:
        run(["/usr/bin/codesign", "--force", "--sign", "-", binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    hashes = {str(p.relative_to(runtime)): sha256(p) for p in sorted(runtime.rglob("*")) if p.is_file() and not p.is_symlink()}
    manifest = {"payload_id": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
                "files": hashes, "version": identity["version"], "architecture": "arm64",
                "provider": provider, "support_directory": identity["support"],
                "python": sys.version.split()[0], "mcp": importlib.metadata.version("mcp") if client else None,
                "git": GIT_VERSION, "tunnel_client": subprocess.check_output([str(client), "--version"], text=True).strip() if client else None}
    (resources / "runtime-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    info = {"CFBundleDevelopmentRegion": "zh_CN", "CFBundleExecutable": "LocalFolders",
            "CFBundleIdentifier": identity["bundle_id"], "CFBundleName": identity["name"],
            "CFBundleDisplayName": identity["name"], "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": identity["version"], "CFBundleVersion": identity["build"], "LSMinimumSystemVersion": "14.0",
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "ChatGPT Local Folders contributors"}
    cache = work / "swift-module-cache"
    cache.mkdir(exist_ok=True)
    iconset = work / "AppIcon.iconset"
    icon = resources / "AppIcon.icns"
    run(["/usr/bin/xcrun", "swift", "-module-cache-path", cache, ROOT / "scripts/draw_folder_icon.swift", provider, iconset])
    run(["/usr/bin/iconutil", "-c", "icns", "-o", icon, iconset])
    info["CFBundleIconFile"] = icon.name
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    run(["/usr/bin/xcrun", "swiftc", "-parse-as-library", "-swift-version", "5", "-O",
         "-target", "arm64-apple-macosx14.0", "-module-cache-path", cache,
         ROOT / "apps/shared/FolderUI.swift", *sorted((ROOT / "apps" / provider).glob("*.swift")), "-o", contents / "MacOS/LocalFolders"])
    run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", app])
    run([sys.executable, ROOT / "scripts/verify_bundle.py", app])
    run(["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, output / identity["archive"]])
    print(app)


if __name__ == "__main__":
    main()
