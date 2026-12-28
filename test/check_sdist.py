"""Verify a source candidate includes its complete isolated test harness."""

import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile


REQUIRED = {
    "conftest.py",
    "check_python_support.py",
    "check_wheel.py",
    "check_sdist.py",
    "check_device_vault.py",
    "release_manifest.py",
    "verify_installed_workspace.py",
}


def verify_and_extract(archive_path, checkout, destination):
    """Reject incomplete, altered or unsafe archives before executing any tests."""
    expected = {p.name: p.read_bytes() for p in (checkout / "test").glob("*.py")}
    if not REQUIRED.issubset(expected):
        raise ValueError("Checkout is missing required test-harness files.")
    prefix = archive_path.name.removesuffix(".tar.gz")
    with tarfile.open(archive_path, "r:gz") as archive:
        members = {}
        for member in archive.getmembers():
            name = PurePosixPath(member.name)
            if (
                name.is_absolute()
                or not name.parts
                or name.parts[0] != prefix
                or ".." in name.parts
                or "\\" in member.name
                or any(":" in part for part in name.parts)
                or str(name) in members
                or not (member.isfile() or member.isdir())
            ):
                raise ValueError("Unsafe or duplicate source archive member.")
            members[str(name)] = member
        for filename, content in expected.items():
            member = members.get(f"{prefix}/test/{filename}")
            if member is None or not member.isfile():
                raise ValueError(f"Missing source archive test harness: {filename}")
            with archive.extractfile(member) as source:
                if source.read() != content:
                    raise ValueError(f"Source archive test harness mismatch: {filename}")
        dockerfile = members.get(f"{prefix}/Dockerfile")
        if dockerfile is None or not dockerfile.isfile():
            raise ValueError("Missing source archive runtime contract: Dockerfile")
        with archive.extractfile(dockerfile) as source:
            if source.read() != (checkout / "Dockerfile").read_bytes():
                raise ValueError("Source archive runtime contract mismatch: Dockerfile")
        archive.extractall(destination, filter="data")
    return destination / prefix


def main():
    checkout = Path(__file__).resolve().parents[1]
    archive, = (checkout / "dist").glob("*.tar.gz")
    with tempfile.TemporaryDirectory() as temporary:
        location = Path(temporary)
        extracted = verify_and_extract(archive, checkout, location)
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        environment.pop("PYTHONPATH", None)
        environment["XDG_CONFIG_HOME"] = str(location / "config")
        environment["XDG_CACHE_HOME"] = str(location / "cache")
        environment["COVERAGE_FILE"] = str(location / ".coverage")
        subprocess.run(
            [
                sys.executable, "-m", "pytest", "-q", "--cov=stellarbot_app",
                "--cov-fail-under=80",
            ],
            cwd=extracted, env=environment, check=True, timeout=300,
        )
    print("Source archive integrity and isolated regression suite passed.")


if __name__ == "__main__":
    main()
