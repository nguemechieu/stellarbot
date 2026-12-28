"""Verify candidate artifact identity and create public SHA-256 checksums."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tomllib


def create_manifest(folder, commit, version):
    if not isinstance(commit,str) or not re.fullmatch(r"[0-9a-f]{40}",commit):
        raise ValueError("Require an exact source commit SHA.")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?",version):
        raise ValueError("Invalid release version.")
    files=sorted(folder.glob("*.whl"))+sorted(folder.glob("*.tar.gz"))
    if (len(files)!=2 or sum(file.suffix==".whl" for file in files)!=1
            or any(not (file.name.startswith("stellarbot-"+version+"-") and file.suffix==".whl"
                        or file.name=="stellarbot-"+version+".tar.gz") for file in files)):
        raise ValueError("Require one matching-version wheel and source archive.")
    artifacts=[]
    for file in files:
        if file.is_symlink() or not file.is_file() or file.stat().st_size<=0:
            raise ValueError("Invalid distribution artifact.")
        with file.open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
        artifacts.append({"filename":file.name,"bytes":file.stat().st_size,"sha256":digest})
    return {"project":"StellarBot","version":version,"source_commit":commit,
            "python":platform.python_version(),"platform":platform.system(),
            "artifacts":artifacts,"status":"candidate_not_published"}


def main():
    root=Path(__file__).resolve().parents[1]
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    if os.environ.get("GITHUB_SHA") not in (None,commit):
        raise ValueError("Checked-out commit differs from workflow commit.")
    version=tomllib.loads((root/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    manifest=create_manifest(root/"dist",commit,version)
    path=root/"dist"/"release-manifest.json"
    path.write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    print(path)


if __name__=="__main__":
    main()
