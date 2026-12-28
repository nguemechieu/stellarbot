import hashlib
import pytest
from release_manifest import create_manifest


def test_manifest_binds_exact_commit_and_artifact_checksum(tmp_path):
    wheel=tmp_path/"stellarbot-1.1.0rc1-py3-none-any.whl"
    sdist=tmp_path/"stellarbot-1.1.0rc1.tar.gz"
    wheel.write_bytes(b"synthetic fixture wheel")
    sdist.write_bytes(b"synthetic fixture sdist")
    manifest=create_manifest(tmp_path,"a"*40,"1.1.0rc1")
    assert manifest["source_commit"]=="a"*40 and manifest["status"]=="candidate_not_published"
    assert manifest["artifacts"][0]["sha256"]==hashlib.sha256(wheel.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match="source commit"):
        create_manifest(tmp_path,"main","1.1.0rc1")
    with pytest.raises(ValueError,match="matching-version"):
        create_manifest(tmp_path,"a"*40,"1.1.0")
    wheel.unlink()
    with pytest.raises(ValueError,match="matching-version"):
        create_manifest(tmp_path,"a"*40,"1.1.0rc1")
