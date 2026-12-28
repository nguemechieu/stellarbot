from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module
import json
import time

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from stellar_sdk import Keypair

from src.modules.engine.smart_bot import SmartBot, PublicHorizonSession, PublicHorizonClient
from src.modules.frames.home import FRAME_MODULES, Home
from src.modules.frames.legacy_app import StellarBot
from src.modules.frames.login import Login
from stellarbot_app.public_account import AccountSnapshot, Balance, ObservationError
from stellarbot_app.settings_manager import SettingsManager


ACCOUNT = Keypair.from_raw_ed25519_public_key(bytes([1]) * 32).public_key
ISSUER = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key


def snapshot(account=ACCOUNT, network="testnet"):
    return AccountSnapshot(account, network, 1, datetime.now(timezone.utc),
        (Balance("XLM", "", Decimal("5"), None, "native"),
         Balance("TEST", ISSUER, Decimal("2"), True, "credit_alphanum4")))


class FixtureServer:
    def __getattr__(self, key):
        if key == "call":
            return lambda: {"_embedded": {"records": []}, "asks": [], "bids": []}
        if key.startswith(("submit", "post")):
            pytest.fail("Unexpected financial submission")
        return lambda *args, **kwargs: self


@pytest.fixture
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(SettingsManager, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: pytest.fail("Unexpected frame error"))
    app = QApplication.instance() or QApplication([])
    window = StellarBot(fetch=snapshot,
                        bot_factory=lambda c, **kw: SmartBot(c, server=FixtureServer(), **kw),
                        offline=True)
    yield app, window
    window.close()
    app.processEvents()


def pump(app, condition):
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert condition()


def test_original_login_opens_all_existing_frames_and_logout(workspace):
    app, window = workspace
    login = window.current_frame
    assert isinstance(login, Login)
    login.account_id_entry.setText(ACCOUNT)
    login.network.setCurrentText("mainnet")
    login.remember_me.setChecked(True)
    login.login_button.click()
    pump(app, lambda: isinstance(window.current_frame, Home))
    assert window.network == "mainnet"
    assert window.account_id == ACCOUNT
    assert window.bot.keypair.public_key == ACCOUNT
    assert not hasattr(window, "secret_key")
    assert json.loads(SettingsManager.SETTINGS_FILE.read_text()) == {
        "account_id": ACCOUNT, "remember_me": True, "network":"mainnet"}
    home = window.current_frame
    assert home.tab_widget.count() == len(FRAME_MODULES) == 16
    for i, (title, (module, name)) in enumerate(FRAME_MODULES.items()):
        home.tab_widget.setCurrentIndex(i)
        app.processEvents()
        expected = getattr(import_module("src.modules.frames." + module), name)
        assert home.tab_widget.widget(i).findChild(expected) is not None, title
    window.logout()
    assert isinstance(window.current_frame, Login)
    assert window.bot is None and window.account_id == "" and window.network is None


def test_invalid_address_and_mismatched_key_never_request_provider(workspace):
    _, window = workspace
    login = window.current_frame
    login._fetch = lambda *a: pytest.fail("Invalid login queried provider")
    login.account_id_entry.setText("invalid")
    login.login_button.click()
    assert "valid" in login.info_label.text()
    login.account_id_entry.setText(ACCOUNT)
    login.secret_key_entry.setText(Keypair.random().secret)
    login.login_button.click()
    assert "does not match" in login.info_label.text()
    assert not login.secret_key_entry.text()


def test_local_matching_key_is_confined_to_trading_session_and_not_transmitted(workspace):
    app, window = workspace
    login = window.current_frame
    test_key = Keypair.random()
    account = test_key.public_key
    called = []
    login._fetch = lambda a, n: (called.append((a, n)), snapshot(a, n))[1]
    login.account_id_entry.setText(account)
    login.secret_key_entry.setText(test_key.secret)
    login.remember_me.setChecked(True)
    login.login_button.click()
    assert not login.secret_key_entry.text()
    pump(app, lambda: isinstance(window.current_frame, Home))
    assert called == [(account, "testnet")]
    assert test_key.secret not in SettingsManager.SETTINGS_FILE.read_text()
    assert window.bot.keypair.public_key == account
    assert not window.bot.keypair.can_sign()
    assert window.signing_session.permits_manual_order("testnet",account)


def test_provider_failure_keeps_login_and_allows_retry(workspace):
    app, window = workspace
    login = window.current_frame
    def unavailable(*args):
        raise ObservationError("Account not activated on the selected network.")
    login._fetch = unavailable
    login.account_id_entry.setText(ACCOUNT)
    login.login_button.click()
    pump(app, lambda: login.login_button.isEnabled())
    assert "not activated" in login.info_label.text()
    assert isinstance(window.current_frame, Login)
    login._fetch = snapshot
    login.login_button.click()
    pump(app, lambda: isinstance(window.current_frame, Home))


def test_network_and_submission_boundary():
    session = PublicHorizonSession("https://horizon-testnet.stellar.org")
    for method, url in [
            ("POST", "https://horizon-testnet.stellar.org/transactions"),
            ("GET", "https://horizon.stellar.org/accounts"),
            ("GET", "http://horizon-testnet.stellar.org/accounts")]:
        with pytest.raises(RuntimeError):
            session.request(method, url)
    client = PublicHorizonClient("https://horizon-testnet.stellar.org")
    with pytest.raises(RuntimeError):
        client.post("https://horizon-testnet.stellar.org/transactions")


def test_original_bot_start_stop_is_research_only(workspace, monkeypatch):
    app, window = workspace
    window.open_account(snapshot())
    bot = window.bot
    monkeypatch.setattr(bot, "_fetch_ohlcv", lambda *a: None)
    monkeypatch.setattr(bot, "execute_trade", lambda *a: pytest.fail("Live execution"))
    window.start_bot()
    thread = bot.thread
    assert thread is not None
    window.start_bot()
    assert bot.thread is thread
    window.logout()
    thread.join(2)
    assert not thread.is_alive()
    assert not bot.running


def test_five_original_chart_types_render_without_pillow(workspace):
    import pandas as pd
    from src.modules.frames.chart_canvas import MarketCanvas, ohlc_rows, transformed_rows
    from src.modules.frames.bar_chart import BarChart
    from src.modules.frames.line_chart import LineChart
    from src.modules.frames.renko import Renko
    from src.modules.frames.heikin_ashi import HeikinAshi
    app, window = workspace
    sample = pd.DataFrame({"Date": pd.date_range("2000-01-01", periods=25),
        "Open": [1+i/10 for i in range(25)], "High": [1.2+i/10 for i in range(25)],
        "Low": [.9+i/10 for i in range(25)], "Close": [1.1+i/10 for i in range(25)],
        "Volume": [1]*25})
    rows = ohlc_rows(sample)
    assert len(rows) == 25
    assert len(transformed_rows(rows, "heikin-ashi")) == 25
    assert transformed_rows(rows, "renko")
    for cls in (BarChart, LineChart, HeikinAshi, Renko):
        frame = cls(None, window, sample)
        frame.show()
        app.processEvents()
        assert frame.canvas.rows and not frame.canvas.grab().isNull()
        frame.refresh_chart()
        frame.close()
    canvas = MarketCanvas(sample, "candle")
    canvas.show()
    app.processEvents()
    assert canvas.rows and not canvas.grab().isNull()
    canvas.zoom(.5)
    assert canvas.visible_count < len(canvas.rows)
    canvas.close()


def test_existing_macd_rsi_rules_continue_to_evaluate(workspace, monkeypatch):
    import pandas as pd
    from types import SimpleNamespace
    from stellarbot_app import market_data
    _, window = workspace
    window.open_account(snapshot())
    bot = window.bot
    requests = []
    def history(network, base, quote, interval, start, end, **kw):
        requests.append((network, base, quote, interval, start, end))
        bars = [{"close": str(1 + i/100)} for i in range(48)]
        return SimpleNamespace(dataset=json.dumps({"candles": bars}).encode())
    monkeypatch.setattr(market_data, "acquire_history", history)
    base, quote = bot._create_trading_pairs()[0]
    frame = bot._fetch_ohlcv(base, quote)
    assert len(frame) == 48
    bot._apply_indicators(frame)
    assert frame[["MACD", "Signal", "RSI"]].iloc[-1].notna().all()
    assert requests[0][0] == "testnet"
    assert requests[0][1] == {"code": "XLM", "issuer": None}
    assert requests[0][2] == {"code": "TEST", "issuer": ISSUER}
    eligible = pd.DataFrame([{"MACD": .3, "Signal": .1, "RSI": 20, "close": 1}])
    assert bot._generate_signal(eligible, "XLM/TEST")["side"] == "BUY"
    with pytest.raises(RuntimeError):
        bot.execute_trade({"side": "BUY"})


def test_pair_selectors_hide_issuer_but_keep_exact_assets(workspace):
    from PySide6.QtCore import Qt
    from src.modules.frames.charts import Charts
    from src.modules.frames.orderbook_frame import OrderBookFrame

    app, window = workspace
    issuer2 = Keypair.from_raw_ed25519_public_key(bytes([3]) * 32).public_key
    window.open_account(AccountSnapshot(ACCOUNT, "testnet", 1, datetime.now(timezone.utc), (
        Balance("XLM", "", Decimal("5"), None, "native"),
        Balance("USDC", ISSUER, Decimal("2"), True, "credit_alphanum4"),
        Balance("USDC", issuer2, Decimal("3"), True, "credit_alphanum4"),
    )))
    home = window.current_frame
    home.tab_widget.setCurrentIndex(list(FRAME_MODULES).index("OrderBook"))
    app.processEvents()
    orderbook = home.tab_widget.currentWidget().findChild(OrderBookFrame)
    assert orderbook is not None
    selector = orderbook.pair_selector
    assert {selector.itemText(i) for i in range(selector.count())} == {"XLM/USDC · 1", "XLM/USDC · 2"}
    assert {selector.itemData(i)[1].issuer for i in range(selector.count())} == {ISSUER, issuer2}
    for i in range(selector.count()):
        assert selector.itemData(i)[1].issuer in selector.itemData(i, Qt.ItemDataRole.ToolTipRole)
    home.tab_widget.setCurrentIndex(list(FRAME_MODULES).index("DexCharting"))
    app.processEvents()
    charts = home.tab_widget.currentWidget().findChild(Charts)
    assert charts is not None
    assert {charts.assets_combobox2.itemText(i) for i in range(2)} == {"USDC · 1", "USDC · 2"}
    charts.assets_combobox2.setCurrentIndex(1)
    charts.add_chart()
    assert charts.notebook.count() == 2
    assert {charts.notebook.tabText(i) for i in range(2)} == {"XLM/USDC · 1 · candle", "XLM/USDC · 2 · candle"}
    assert {charts.notebook.widget(i).pair_key[3] for i in range(2)} == {ISSUER, issuer2}


def test_soroban_studio_available_without_wallet_signing(workspace, monkeypatch):
    from src.modules.frames.soroban_studio import SorobanStudio
    from PySide6.QtWidgets import QLabel
    app, window = workspace
    login = window.current_frame
    login.account_id_entry.setText(ACCOUNT)
    login.network.setCurrentText("mainnet")
    login.login_button.click()
    pump(app, lambda: isinstance(window.current_frame, Home))
    opened = []
    def observe(dialog):
        opened.append(dialog.windowTitle())
        assert not dialog.trusted.isChecked()
        assert any("No transactions" in label.text() for label in dialog.findChildren(QLabel))
        return 0
    monkeypatch.setattr(SorobanStudio, "exec", observe)
    tools = next(action.menu() for action in window.current_frame.menu_bar.actions()
                 if action.text() == "&Tools")
    next(action for action in tools.actions() if action.text() == "Soroban Studio").trigger()
    assert opened == ["StellarBot · Soroban Studio"]
    assert not window.manual_trading_ready()
