"""Portable checks for the Windows installer input and removal inventory."""
import importlib.util
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_candidate", ROOT / "packaging/windows/build_candidate.py")
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)


def test_uninstall_inventory_removes_shipped_files_only(tmp_path):
    payload = tmp_path / "payload"
    payload.mkdir()
    nested = payload / "_internal"
    nested.mkdir()
    (payload / "StellarBot.exe").write_bytes(b"fixture")
    (nested / "Qt.dll").write_bytes(b"fixture")
    out = tmp_path / "remove.nsh"
    candidate.create_uninstall_inventory(payload, out)
    assert out.read_text().splitlines() == [
        'Delete "$INSTDIR\\StellarBot.exe"',
        'Delete "$INSTDIR\\_internal\\Qt.dll"',
        'RMDir "$INSTDIR\\_internal"',
    ]
    assert "RMDir /r" not in (ROOT / "packaging/windows/stellarbot.nsi").read_text()


def test_reject_unsafe_payload_names(tmp_path):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "bad$VAR.dll").touch()
    with pytest.raises(ValueError, match="Unsafe payload"):
        candidate.create_uninstall_inventory(payload, tmp_path / "remove.nsh")


def test_installer_scopes_and_artifact_checksum(tmp_path):
    script = (ROOT / "packaging/windows/stellarbot.nsi").read_text()
    assert "RequestExecutionLevel user" in script
    assert 'HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\StellarBot-' in script
    assert 'RMDir /r' not in script
    fixture = tmp_path / "artifact"
    fixture.write_bytes(b"abc")
    assert candidate.digest(fixture) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
