import io
import tarfile

import pytest

from check_sdist import REQUIRED, verify_and_extract
from check_device_vault import check_device_vault, main
from src.modules.engine.credential_vault import VaultError


def make_archive(tmp_path, *, missing=None, corrupt=None, unsafe=False):
    checkout = tmp_path / "checkout"
    (checkout / "test").mkdir(parents=True)
    archive = tmp_path / "stellarbot-1.1.0rc10.tar.gz"
    dockerfile = b"FROM python:3.12-slim\n"
    (checkout / "Dockerfile").write_bytes(dockerfile)
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo("stellarbot-1.1.0rc10/Dockerfile")
        member.size = len(dockerfile)
        tar.addfile(member, io.BytesIO(dockerfile))
        for filename in REQUIRED:
            content = b"fixture"
            (checkout / "test" / filename).write_bytes(content)
            if filename == missing:
                continue
            data = b"changed" if filename == corrupt else content
            member = tarfile.TarInfo(f"stellarbot-1.1.0rc10/test/{filename}")
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
        if unsafe:
            member = tarfile.TarInfo("stellarbot-1.1.0rc10/../outside")
            tar.addfile(member)
    return archive, checkout


@pytest.mark.parametrize("kwargs,expected", [
    ({"missing": "conftest.py"}, "Missing"),
    ({"corrupt": "conftest.py"}, "mismatch"),
    ({"unsafe": True}, "Unsafe"),
])
def test_invalid_source_archive_rejected_before_extract(tmp_path, kwargs, expected):
    archive, checkout = make_archive(tmp_path, **kwargs)
    target = tmp_path / "output"
    with pytest.raises(ValueError, match=expected):
        verify_and_extract(archive, checkout, target)
    assert not target.exists()


def test_complete_archive_extracted(tmp_path):
    archive, checkout = make_archive(tmp_path)
    extracted = verify_and_extract(archive, checkout, tmp_path / "output")
    assert (extracted / "test" / "conftest.py").read_bytes() == b"fixture"


class FakeVault:
    def __init__(self, *, available=True, forget_fails=False, mismatch=False):
        self.ready = available
        self.fail = forget_fails
        self.mismatch = mismatch
        self.saved = {}

    def available(self):
        return self.ready

    def save(self, network, address, value):
        assert network == "testnet"
        self.saved[network, address] = value

    def load(self, network, address):
        if (network, address) not in self.saved:
            raise VaultError("No saved secret for this wallet and network.")
        return "mismatch" if self.mismatch else self.saved[network, address]

    def forget(self, network, address):
        if self.fail:
            raise VaultError("Could not remove the saved secret.")
        del self.saved[network, address]


@pytest.mark.parametrize("kwargs,code", [
    ({}, 0),
    ({"available": False}, 2),
    ({"forget_fails": True}, 1),
    ({"mismatch": True}, 1),
])
def test_device_vault_acceptance_fail_closed(kwargs, code):
    vault = FakeVault(**kwargs)
    actual, message = check_device_vault(vault)
    assert actual == code
    assert not any(value in message for value in vault.saved.values())
    assert bool(vault.saved) == kwargs.get("forget_fails", False)


def test_device_check_requires_opt_in(capsys):
    assert main([]) == 2
    assert "--check" in capsys.readouterr().out
