"""Verify the built distribution outside the source checkout."""
import os
from pathlib import Path
import subprocess
import tempfile
import venv
import zipfile

root = Path(__file__).resolve().parents[1]
wheel, = (root / "dist").glob("*.whl")
with zipfile.ZipFile(wheel) as z:
    names = z.namelist()
    assert "stellarbot.py" in names
    assert "stellarbot_app/watch_account.py" in names
    assert not any(n.startswith("src/") or n.endswith((".db", ".pkl", ".csv", ".log", ".exe"))
                   for n in names)
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp)
    env = path / "installed"
    venv.EnvBuilder(with_pip=True).create(env)
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", str(wheel)], check=True, cwd=path)
    subprocess.run([str(python), "-m", "stellarbot", "--version"], check=True, cwd=path)
    subprocess.run([str(python), "-m", "stellarbot", "--smoke-test"], check=True, cwd=path,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
