from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module, metadata
from pathlib import Path
import sys
import time

from PySide6.QtWidgets import QApplication, QMessageBox
from stellar_sdk import Keypair
from stellarbot_app.public_account import AccountSnapshot, Balance
from stellarbot_app.settings_manager import SettingsManager
from src.modules.engine.smart_bot import SmartBot
from src.modules.frames.home import FRAME_MODULES, Home
from src.modules.frames.login import Login
from src.modules.frames.legacy_app import StellarBot

expected = sys.argv[1]
for distribution in ("PySide6", "PySide6-Essentials", "PySide6-Addons", "shiboken6"):
    assert metadata.version(distribution) == expected, distribution

class FixtureServer:
    def __getattr__(self, key):
        if key == "call":
            return lambda: {"_embedded": {"records": []}, "asks": [], "bids": []}
        if key.startswith(("submit", "post")):
            raise AssertionError("No financial submissions allowed in wheel verification")
        return lambda *args, **kwargs: self

def snapshot(account, network):
    issuer = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key
    return AccountSnapshot(account, network, 1, datetime.now(timezone.utc),
        (Balance("XLM", "", Decimal("5"), None, "native"),
         Balance("TEST", issuer, Decimal("2"), True, "credit_alphanum4")))

def unexpected_dialog(*args, **kwargs):
    raise AssertionError("Unexpected error dialog in installed workspace")

QMessageBox.critical = unexpected_dialog
SettingsManager.SETTINGS_FILE = Path("wheel-smoke-settings.json")
app = QApplication.instance() or QApplication([])
window = StellarBot(fetch=snapshot,
    bot_factory=lambda c, **kw: SmartBot(c, server=FixtureServer(), **kw), offline=True)
try:
    login = window.current_frame
    assert isinstance(login, Login)
    assert "Watch-only" in login.login_button.text()
    login.account_id_entry.setText(Keypair.from_raw_ed25519_public_key(bytes([1]) * 32).public_key)
    login.login_button.click()
    deadline = time.monotonic() + 5
    while not isinstance(window.current_frame, Home) and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert isinstance(window.current_frame, Home), "Installed login failed"
    home = window.current_frame
    assert home.tab_widget.count() == len(FRAME_MODULES) == 16
    for index, (title, (module, name)) in enumerate(FRAME_MODULES.items()):
        home.tab_widget.setCurrentIndex(index)
        app.processEvents()
        frame = getattr(import_module("src.modules.frames." + module), name)
        assert home.tab_widget.widget(index).findChild(frame) is not None, title
    # The original installed DexCharting entry now hosts the unified terminal.
    from src.modules.frames.charts import Charts
    home.tab_widget.setCurrentIndex(list(FRAME_MODULES).index("DexCharting"))
    app.processEvents()
    desk=home.tab_widget.currentWidget().findChild(Charts)
    assert desk is not None and desk.splitter.count()==4 and desk.activity.count()==4
    assert desk.ticket.pair==desk.depth.pair_selector.currentData()==desk.recent.pair
    assert not desk.ticket.review.isEnabled()
    assert not desk.grab().isNull()
    assert desk.wallet_balances is not None
    from src.modules.frames.bot_mandate_dialog import BotMandateDialog
    from src.modules.engine.bot_execution import BotExecutor
    mandate=BotMandateDialog(window)
    assert not window.signing_remaining() and window.bot.automation is None
    assert mandate.market.count()>0
    mandate.reject()
    print("Installed wheel: integrated Stellar DEX terminal and bot mandate open offline.")
    # Each newly added institutional tool must import and construct from the
    # installed wheel, with the offline fixture blocking all live operations.
    from PySide6.QtCore import QSettings
    from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
    from src.modules.frames.portfolio_exposure import PortfolioExposureDialog
    from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
    from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog
    from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
    from stellarbot_app.market_watchlist import terminal_pairs
    catalog=terminal_pairs(window.bot._create_trading_pairs())
    settings=QSettings(str(Path("wheel-smoke-market.ini").resolve()),QSettings.IniFormat)
    journal=PendingOperationJournal(QSettings(str(Path("wheel-smoke-operations.ini").resolve()),QSettings.IniFormat))
    dialogs=(MarketIntelligenceDialog(home,window,catalog),
             PortfolioExposureDialog(home,window),
             MarketWatchlistDialog(home,window,catalog,settings=settings),
             ExecutionMonitorDialog(home,window,journal=journal))
    for dialog in dialogs:
        dialog.show()
        app.processEvents()
        assert not dialog.grab().isNull()
        dialog.reject()
    print("Installed wheel: four institutional-tool dialogs open offline.")
    window.logout()
    assert isinstance(window.current_frame, Login)
    assert window.bot is None
finally:
    window.close()
    app.processEvents()
print("Installed wheel: login and all 16 existing frames verified offline.")

