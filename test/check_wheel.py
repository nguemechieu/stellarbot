"""Verify the built distribution outside the source checkout."""
import os
import tomllib
from email.parser import BytesParser
from pathlib import Path
import subprocess
import tempfile
import venv
import zipfile
from packaging.specifiers import SpecifierSet

root = Path(__file__).resolve().parents[1]
wheel, = (root / "dist").glob("*.whl")
project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
qt_requirement, = [value for value in project["dependencies"] if value.startswith("PySide6==")]
qt_version = qt_requirement.split("==", 1)[1]
with zipfile.ZipFile(wheel) as z:
    names = z.namelist()
    metadata_name, = [name for name in names if name.endswith(".dist-info/METADATA")]
    metadata = BytesParser().parsebytes(z.read(metadata_name))
    expected_python = SpecifierSet(">=3.11,<3.14")
    assert SpecifierSet(metadata["Requires-Python"]) == SpecifierSet(project["requires-python"]) == expected_python
    assert qt_requirement in [requirement.replace(" ", "") for requirement in metadata.get_all("Requires-Dist", [])]
    assert "stellarbot.py" in names
    assert "stellarbot_app/watch_account.py" in names
    assert "src/modules/frames/login.py" in names
    assert "src/modules/frames/home.py" in names
    assert "src/modules/engine/smart_bot.py" in names
    for required in ("stellarbot_app/market_intelligence.py",
                     "stellarbot_app/market_alerts_streaming.py",
                     "stellarbot_app/portfolio_risk.py",
                     "stellarbot_app/execution_monitor.py",
                     "src/modules/frames/execution_monitor_dialog.py",
                     "src/modules/frames/dex_terminal_panels.py",
                     "src/modules/frames/bot_mandate_dialog.py",
                     "src/modules/engine/bot_execution.py",
                     "src/modules/engine/session_signing.py",
                     "src/modules/engine/credential_vault.py",
                     "stellarbot_app/workspace_preferences.py",
                     "src/modules/frames/market_intelligence_dialog.py",
                     "src/modules/frames/portfolio_exposure.py"):
        assert required in names, required
    assert not any(n.startswith(("src/bot/", "src/modules/classes/")) or n.endswith((".db", ".pkl", ".csv", ".log", ".exe"))
                   for n in names)
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp)
    env = path / "installed"
    venv.EnvBuilder(with_pip=True).create(env)
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", "--upgrade", "pip", "setuptools>=84.1,<90"], check=True, cwd=path)
    subprocess.run([str(python), "-m", "pip", "install", str(wheel)], check=True, cwd=path)
    subprocess.run([str(python), "-m", "stellarbot", "--version"], check=True, cwd=path)
    subprocess.run([str(python), "-m", "stellarbot", "--smoke-test"], check=True, cwd=path,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    # Verify the entire original installed workspace, not just its startup window.
    workspace_check = path / "verify_workspace.py"
    workspace_check.write_bytes((root / "test" / "verify_installed_workspace.py").read_bytes())
    subprocess.run([str(python), str(workspace_check), qt_version], check=True, cwd=path,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=90)
    # Exercise the installed offline research command outside the source tree.
    import json
    from stellar_sdk import Keypair

    issuer = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key
    dataset = path / "synthetic-candles.json"
    dataset.write_text(json.dumps({
        "network": "testnet", "base": {"code": "XLM", "issuer": None},
        "quote": {"code": "TEST", "issuer": issuer}, "interval_seconds": 60,
        "source": "synthetic installed-wheel regression fixture",
        "candles": [{"open_time": i * 60, "open": "2", "high": "2",
                     "low": "2", "close": "2", "volume": "100"} for i in range(40)],
    }), encoding="utf-8")
    result = subprocess.run(
        [str(python), "-m", "stellarbot", "research", "--dataset", str(dataset),
         "--as-of", "2400"], check=True, cwd=path, text=True, capture_output=True,
    )
    report = json.loads(result.stdout)
    assert report["mode"] == "offline_paper_research"
    assert report["status"] == "no_trades"
    assert report["simulated_fill_count"] == 0
    print("Installed-wheel offline research smoke passed.")
    subprocess.run([str(python), "-m", "stellarbot", "market-data", "--help"],
                   cwd=path, check=True)


