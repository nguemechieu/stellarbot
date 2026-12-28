import ast
import json
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from stellar_sdk import Keypair

from stellarbot_app.public_account import ObservationError, fetch_account, valid_account
from stellarbot_app.settings_manager import SettingsManager

# Deterministic public points only; no customer keys or generated secrets in fixtures.
ACCOUNT = Keypair.from_raw_ed25519_public_key(bytes([1]) * 32).public_key
ISSUER = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key


def record():
    return {
        "account_id": ACCOUNT,
        "last_modified_ledger": 123,
        "balances": [
            {"asset_type": "native", "balance": "12.345"},
            {"asset_type": "credit_alphanum4", "asset_code": "USDC",
             "asset_issuer": ISSUER, "balance": "0", "is_authorized": False},
            {"asset_type": "liquidity_pool_shares", "liquidity_pool_id": "a" * 64,
             "balance": "1.0"},
        ],
    }


def fake_get(body=None, status=200):
    return lambda url, **kwargs: SimpleNamespace(status_code=status, json=lambda: body)


def test_public_observation():
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs))
        return fake_get(record())(url, **kwargs)
    result = fetch_account(ACCOUNT, "testnet", get=get)
    assert calls == [(f"https://horizon-testnet.stellar.org/accounts/{ACCOUNT}",
                      {"timeout": (3, 8), "allow_redirects": False})]
    assert result.balances[0].amount == Decimal("12.345")
    assert result.balances[1].issuer == ISSUER and result.balances[1].authorized is False
    assert result.balances[2].code == "Pool share"
    assert result.ledger == 123 and result.observed_at.tzinfo
    assert valid_account(ACCOUNT)


@pytest.mark.parametrize("account,network", [("bad", "testnet"), (ACCOUNT, "other"), (None, "mainnet")])
def test_bad_scope_never_calls_horizon(account, network):
    with pytest.raises(ObservationError):
        fetch_account(account, network, get=lambda *_a, **_k: pytest.fail("unexpected request"))


@pytest.mark.parametrize("status", [404, 429, 301, 500])
def test_provider_failures(status):
    with pytest.raises(ObservationError):
        fetch_account(ACCOUNT, "mainnet", get=fake_get(status=status))


@pytest.mark.parametrize("change", [
    {"account_id": ISSUER}, {"last_modified_ledger": 0}, {"balances": []}, {"balances": None},
    {"balances": [{"asset_type": "native", "balance": "NaN"}]},
    {"balances": [{"asset_type": "native", "balance": "-1"}]},
    {"balances": [{"asset_type": "native", "balance": "0.000000001"}]},
    {"balances": [{"asset_type": "native", "balance": "0"}] * 2},
    {"balances": [{"asset_type": "credit_alphanum4", "asset_code": "USDC",
                   "asset_issuer": "wrong", "balance": "1"}]},
    {"balances": [{"asset_type": "liquidity_pool_shares", "liquidity_pool_id": "bad", "balance": "1"}]},
    {"balances": [{"asset_type": "unknown", "balance": "1"}]},
])
def test_reject_invalid_evidence(change):
    with pytest.raises(ObservationError):
        fetch_account(ACCOUNT, "testnet", get=fake_get(record() | change))


def test_sanitize_transport_error():
    def get(*_a, **_k):
        raise requests.Timeout("sensitive-detail")
    with pytest.raises(ObservationError) as err:
        fetch_account(ACCOUNT, "mainnet", get=get)
    assert "sensitive-detail" not in str(err.value)


def test_only_public_settings(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(SettingsManager, "SETTINGS_FILE", path)
    SettingsManager.save_settings({"account_id": ACCOUNT, "remember_me": True,
                                   "secret_key": "never-save-me", "nested": {"token": "bad"}})
    assert json.loads(path.read_text()) == {"account_id": ACCOUNT, "remember_me": True}
    path.write_text('{"secret_key":"old-value","remember_me":true,"account_id":"bad"}')
    assert SettingsManager.load_settings() == {"remember_me": False, "account_id": ""}
    path.write_text("broken")
    assert SettingsManager.load_settings() == {}


def test_no_signing_in_supported_package():
    root = Path(__file__).resolve().parents[1] / "stellarbot_app"
    forbidden = {"from_secret", "sign", "submit_transaction", "secret", "secret_key"}
    for source in root.glob("*.py"):
        tree = ast.parse(source.read_text())
        assert not {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} & forbidden


def test_actual_gui_offscreen(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from stellarbot_app.watch_account import WatchAccountWindow
    app = QApplication.instance() or QApplication([])
    window = WatchAccountWindow(fetch=lambda a, n: fetch_account(a, n, get=fake_get(record())))
    window.show()
    window.refresh.click()
    assert "valid" in window.status.text()
    window.account.setText(ACCOUNT)
    window.refresh.click()
    end = time.monotonic() + 5
    while not window.refresh.isEnabled() and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    assert window.table.rowCount() == 3
    assert "testnet" in window.status.text()
    window.network.setCurrentText("mainnet")
    assert window.table.rowCount() == 0
    window._completed(window._generation - 1, None, "old result")
    assert "old result" not in window.status.text()
    window.close()


def test_repository_does_not_track_local_secrets_or_builds():
    import subprocess
    root = Path(__file__).resolve().parents[1]
    if not (root / ".git").exists():
        pytest.skip("Source checkout metadata is not present")
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    forbidden_roots = {".venv", "Lib", "Scripts", "build", "dist", ".idea", "__pycache__",
                       "stellarbot.egg-info", "logs", ".ipynb_checkpoints"}
    forbidden_names = {"config.ini", "user_settings.json", ".pypirc", "pyvenv.cfg"}
    for path in tracked:
        if not path:
            continue
        p = Path(path)
        assert p.parts[0] not in forbidden_roots
        assert "__pycache__" not in p.parts
        assert p.name not in forbidden_names
        assert not p.name.startswith(".env")
        assert p.suffix.lower() not in {".db", ".pkl", ".log", ".csv", ".xlsx", ".exe", ".pyc"}
