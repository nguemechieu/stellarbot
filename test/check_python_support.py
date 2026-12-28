"""Fail before dependency installation if the package and runtime contract diverge."""
from pathlib import Path
import sys
import tomllib
import re

SUPPORTED=(3,11),(3,12),(3,13)
REQUIRES_PYTHON=">=3.11,<3.14"


def validate(root, runtime):
    metadata=tomllib.loads((root/"pyproject.toml").read_text(encoding="utf-8"))
    declared=metadata["project"]["requires-python"]
    if declared.replace(" ","")!=REQUIRES_PYTHON:
        raise ValueError(f"Unsupported package metadata: {declared!r}; tested release contract is {REQUIRES_PYTHON}.")
    if tuple(runtime[:2]) not in SUPPORTED:
        raise ValueError(f"Unsupported build Python {runtime[0]}.{runtime[1]}.")
    docker=(root/"Dockerfile").read_text(encoding="utf-8")
    match=re.search(r"^FROM python:(\d+)\.(\d+)(?:[-\s]|$)",docker,re.MULTILINE)
    if not match or tuple(map(int,match.groups())) not in SUPPORTED:
        raise ValueError("Docker base image is outside the tested Python matrix.")


if __name__=="__main__":
    try:
        validate(Path(__file__).resolve().parents[1],sys.version_info)
    except (OSError,KeyError,ValueError) as error:
        sys.exit(str(error))
    print("Verified Python release compatibility (3.11–3.13).")
