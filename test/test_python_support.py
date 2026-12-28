from pathlib import Path
import pytest
from check_python_support import validate


def test_release_python_contract():
    root=Path(__file__).resolve().parents[1]
    for runtime in [(3,11),(3,12),(3,13)]:
        validate(root,runtime)
    with pytest.raises(ValueError,match="Unsupported build"):
        validate(root,(3,15))


def test_changed_metadata_is_rejected_before_installation(tmp_path):
    (tmp_path/"pyproject.toml").write_text('[project]\nrequires-python=">=3.15"\n')
    (tmp_path/"Dockerfile").write_text("FROM python:3.12-slim\n")
    with pytest.raises(ValueError,match="Unsupported package metadata"):
        validate(tmp_path,(3,12))
    (tmp_path/"pyproject.toml").write_text('[project]\nrequires-python=">=3.11,<3.14"\n')
    (tmp_path/"Dockerfile").write_text("FROM python:3.15-slim\n")
    with pytest.raises(ValueError,match="Docker base image"):
        validate(tmp_path,(3,12))
