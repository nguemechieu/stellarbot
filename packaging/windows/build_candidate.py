"""Build and smoke-test an unsigned Windows candidate; no publishing or signing."""

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tomllib
import time
from importlib.metadata import distributions, version

ROOT = Path(__file__).resolve().parents[2]
PYINSTALLER = "6.22.3"
HOOKS = "2026.11"
NSIS = "3.13"


def run(args, *, cwd, env=None, timeout=600):
    subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, timeout=timeout, check=True)


def candidate_identity(root):
    project_version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?", project_version):
        raise ValueError("Unexpected project version")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or os.environ.get("GITHUB_SHA", commit) != commit:
        raise ValueError("Checked-out commit differs from workflow commit")
    return project_version, commit


def freeze(root, work):
    from src.modules.frames.home import FRAME_MODULES

    hidden = [f"src.modules.frames.{module}" for module, _ in FRAME_MODULES.values()]
    hidden += ["keyring.backends.Windows"]
    args = [
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
        "--onedir", "--windowed", "--noupx", "--name", "StellarBot",
        "--distpath", work / "bundle", "--workpath", work / "build",
        "--specpath", work, "--paths", root, "--copy-metadata", "stellarbot",
        "--copy-metadata", "keyring", "--icon", root / "stellarbot.ico",
    ]
    for module in sorted(set(hidden)):
        args.extend(["--hidden-import", module])
    args.append(root / "stellarbot.py")
    run(args, cwd=root)
    return work / "bundle" / "StellarBot"


def create_uninstall_inventory(payload, destination):
    """Delete only files actually shipped; preserve unknown user-created files."""
    entries = sorted(payload.rglob("*"), key=lambda path: path.relative_to(payload).as_posix())
    for entry in entries:
        relative = entry.relative_to(payload)
        if entry.is_symlink() or any(not re.fullmatch(r"[A-Za-z0-9_.+@ ()-]+", part)
                                     for part in relative.parts):
            raise ValueError("Unsafe payload path")
    lines = []
    for entry in entries:
        if entry.is_file():
            lines.append('Delete "$INSTDIR\\' + str(entry.relative_to(payload)).replace("/", "\\") + '"')
    for entry in sorted((entry for entry in entries if entry.is_dir()),
                        key=lambda path: len(path.parts), reverse=True):
        lines.append('RMDir "$INSTDIR\\' + str(entry.relative_to(payload)).replace("/", "\\") + '"')
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("A Windows x64 build host is required")
    for package, expected in (("pyinstaller", PYINSTALLER), ("pyinstaller-hooks-contrib", HOOKS)):
        if version(package) != expected:
            raise RuntimeError(f"Expected {package} {expected}")
    project_version, commit = candidate_identity(ROOT)
    compiler = Path(os.environ["NSIS_COMPILER"]).resolve(strict=True)
    compiler_version = subprocess.check_output([str(compiler), "/VERSION"], text=True).strip()
    if not re.match(rf"^v?{re.escape(NSIS)}(?:$|[. -])", compiler_version):
        raise RuntimeError(f"Unexpected NSIS version: {compiler_version}")
    work = ROOT / "windows-candidate-work"
    output = ROOT / "windows-candidate"
    work.mkdir(exist_ok=False)
    output.mkdir(exist_ok=False)
    payload = freeze(ROOT, work)
    inventory = work / "uninstall-files.nsh"
    create_uninstall_inventory(payload, inventory)
    installer = output / f"StellarBot-{project_version}-windows-x64-unsigned.exe"
    run([compiler, f"/DVERSION={project_version}", f"/DPAYLOAD={payload}",
         f"/DOUTPUT={installer}", f"/DUNINSTALL_FILES={inventory}", ROOT / "packaging/windows/stellarbot.nsi"], cwd=ROOT)
    if not installer.is_file() or installer.stat().st_size <= 0:
        raise RuntimeError("Missing installer")
    # Smoke in an isolated working directory, with synthetic account and no
    # network/signing. CI runs as a disposable user, not a customer's desktop.
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    env.pop("PYTHONPATH", None)
    local = Path(env["LOCALAPPDATA"]) / "StellarBot"
    installed = local / "candidates" / project_version
    if installed.exists():
        raise RuntimeError("Candidate path already exists; refusing to replace")
    # Launch install only on explicitly designated disposable CI host.
    if env.get("CI") != "true" or env.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Installer smoke requires a disposable GitHub Actions runner")
    run([installer, "/S"], cwd=work, env=env, timeout=180)
    working = work / "smoke"
    working.mkdir()
    run([installed / "StellarBot.exe", "--smoke-test"], cwd=working, env=env, timeout=120)
    # User data survives uninstall. The sentinel is CI-generated, never a key.
    sentinel = local / "data" / "ci-uninstall-sentinel.txt"
    if sentinel.exists():
        raise RuntimeError("Unexpected existing smoke sentinel")
    sentinel.write_text("fixture only", encoding="utf-8")
    run([installed / "Uninstall.exe", "/S"], cwd=working, env=env, timeout=180)
    # The NSIS uninstaller may copy itself and exit before the child finishes.
    deadline = time.monotonic() + 120
    while installed.exists() and time.monotonic() < deadline:
        time.sleep(1)
    if installed.exists() or sentinel.read_text(encoding="utf-8") != "fixture only":
        raise RuntimeError("Uninstall failed or removed user data")
    sentinel.unlink()
    manifest = {
        "project": "StellarBot", "version": project_version, "source_commit": commit,
        "python": platform.python_version(), "platform": "Windows x64",
        "pyinstaller": PYINSTALLER, "hooks": HOOKS, "nsis": compiler_version,
        "build_dependencies": sorted({f"{item.metadata['Name']}=={item.version}" for item in distributions()}),
        "status": "unsigned_candidate_not_published", "smoke": "install_launch_uninstall_passed",
        "artifacts": [{"filename": installer.name, "bytes": installer.stat().st_size,
                       "sha256": digest(installer)}],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Unsigned Windows candidate installed, launched offline and uninstalled.")


if __name__ == "__main__":
    main()
