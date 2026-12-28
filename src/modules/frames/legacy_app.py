import faulthandler
import logging
import sys
import traceback
from typing import Optional, Callable

import pandas as pd
from PySide6 import QtGui, QtCore
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QVBoxLayout, QMessageBox,
    QSystemTrayIcon, QMenu, QWidget, QTextEdit, QPushButton, QLabel
)

# --- Local imports ---
from src.modules.engine.db_manager import DatabaseManager
from src.modules.engine.settings_manager import SettingsManager
from src.modules.engine.smart_bot import SmartBot
from src.modules.frames import about, help, home, login, preferences
from src.modules.frames.theme_manager import ThemeManager
from stellarbot_app.brand import brand_icon
from stellarbot_app.public_account import fetch_account
from stellarbot_app.workspace_preferences import WorkspacePreferences
from src.modules.frames.desktop_chrome import desktop_style, recover_geometry


# ============================================================
# Global Exception Hook
# ============================================================
def exception_hook(exc_type, exc_value, exc_traceback):
    """Handle uncaught exceptions globally."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    logging.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback))
    QtCore.QTimer.singleShot(0, lambda: QMessageBox.critical(
        None, "Critical Error", f"An unexpected error occurred:\n{exc_value}"
    ))


# ============================================================
# Background Worker
# ============================================================
class Worker(QtCore.QObject):
    """Generic background worker for threaded tasks."""
    finished = QtCore.Signal(object)
    error = QtCore.Signal(Exception)

    def __init__(self, fn: Callable):
        super().__init__()
        self.fn = fn

    @QtCore.Slot()
    def run(self):
        try:
            result = self.fn()
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(e)


# ============================================================
# Utility: Database Setup
# ============================================================
def setup_database():
    """Initialize the local database and tables."""
    try:
        dbm = DatabaseManager("StellarBot.db")
        db = dbm.db
        db.executescript("""
                         CREATE TABLE IF NOT EXISTS assets (
                                                               id INTEGER PRIMARY KEY AUTOINCREMENT,
                                                               asset_code TEXT NOT NULL,
                                                               asset_issuer TEXT NOT NULL,
                                                               image TEXT DEFAULT 'default.png'
                         );

                         CREATE TABLE IF NOT EXISTS ohlcv_data (
                                                                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                                                                   account_id TEXT NOT NULL,
                                                                   open_time TEXT NOT NULL,
                                                                   close_time TEXT NOT NULL,
                                                                   low TEXT NOT NULL,
                                                                   high TEXT NOT NULL,
                                                                   close TEXT NOT NULL,
                                                                   volume TEXT NOT NULL
                         );
                         """)
        db.commit()
        return db
    except Exception as e:
        logging.error("Database setup failed", exc_info=True)
        return None


# ============================================================
# Main Application
# ============================================================
class StellarBot(QMainWindow):
    """Main GUI controller and trading orchestrator."""

    log_signal = QtCore.Signal(str)  # Thread-safe log signal

    def __init__(self, *, fetch=fetch_account, bot_factory=SmartBot, offline=False):
        super().__init__()
        self.fetch_account = fetch
        self.bot_factory = bot_factory
        self.offline = offline
        self._closing = False
        self.network = None
        self.account_snapshot = None
        self.signing_session = None
        self._authorization_epoch=0
        self._authorizing_trading=False
        self.signing_timer = QtCore.QTimer(self)
        self.signing_timer.timeout.connect(self.signing_remaining)
        self.signing_timer.start(1000)
        self.research_window = None
        self._retired_research = []
        from stellarbot_app.research import ResearchConfig
        self.research_config = ResearchConfig()
        self.setWindowTitle("StellarBot")
        self.setWindowIcon(brand_icon())
        self.setMinimumSize(860, 580)
        self.window_preferences=WorkspacePreferences()
        self.apply_appearance(self.window_preferences.get("appearance","dark"))
        areas=[screen.availableGeometry() for screen in QApplication.screens()]
        self.setGeometry(recover_geometry(self.window_preferences.get("window_position"),
                                          self.window_preferences.get("window_size"), areas))
        if self.window_preferences.get("maximized",False):
            self.setWindowState(QtCore.Qt.WindowState.WindowMaximized)

        # --- Logger ---
        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s - %(levelname)s - %(message)s")
        self.logger = logging.getLogger("StellarBot")

        # --- Config & Data ---
        self.settings = SettingsManager()
        self.settings.load_settings()
        self.effects_df=pd.DataFrame()
        # --- DataFrames ---
        self.transaction_df = pd.DataFrame()
        self.trade_history = pd.DataFrame(columns=["symbol", "side", "amount", "price", "result", "timestamp"])
        self.accounts_balances_df = pd.DataFrame()
        self.orders_df = pd.DataFrame()
        self.effects_df = pd.DataFrame()
        self.ledger_df = pd.DataFrame()
        self.liquidity_df = pd.DataFrame()
        self.payments_df = pd.DataFrame()
        self.backtest_results = pd.DataFrame()
        self.server=None
        self.server_msg={'message':'', 'error':''}


        self.db = None
        self.bot: Optional[SmartBot] =None
        self.current_frame: Optional[QWidget] = None
        self.tray_icon: Optional[QSystemTrayIcon] = None

        self.db_thread = None
        self.db_worker = None

        self.account_id = ""
        self.liquidity_df = pd.DataFrame()

        self.server_msg = {"status": "OFF", "message": "", "info": "", "error": ""}

        # --- UI setup ---
        self.log_signal.connect(self._log_to_console)
        self.console_log = None
        if QSystemTrayIcon.isSystemTrayAvailable() and not offline:
            self._init_tray_icon()
        self.show_frame("Login")



# ============================================================
    # Database Init
    # ============================================================
    def _init_async_db(self):
        """Initialize database in background thread safely."""
        self.db_thread = QtCore.QThread(self)
        self.db_worker = Worker(setup_database)
        self.db_worker.moveToThread(self.db_thread)

        self.db_worker.finished.connect(self._on_db_ready)
        self.db_worker.error.connect(lambda e: self.show_error(f"DB Error: {e}"))
        self.db_thread.started.connect(self.db_worker.run)

        self.db_thread.start()

    def _on_db_ready(self, db):
        if not db:
            self.show_error("Failed to initialize database.")
            return
        self.db = db
        self.logger.info("✅ Database initialized successfully.")
        self.show_frame("Login")

    # ============================================================
    # Tray Icon
    # ============================================================
    def _init_tray_icon(self):
        self.tray_icon = QSystemTrayIcon(brand_icon(), self)
        menu = QMenu()
        menu.addAction("Show", self.show)
        menu.addAction("Start Bot", self.start_bot)
        menu.addAction("Stop Bot", self.stop_bot)
        menu.addSeparator()
        menu.addAction("Exit", self.close)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.show()

    def notify(self, message: str, title="StellarBot"):
        """Show tray notification safely."""
        if self.tray_icon:
            self.tray_icon.showMessage(title, message, QSystemTrayIcon.Information)

    # ============================================================
    # Console Panel
    # ============================================================
    def _init_console_panel(self):
        console_widget = QWidget()
        layout = QVBoxLayout(console_widget)

        self.console_log = QTextEdit(readOnly=True)
        self.console_log.setStyleSheet("background-color:#1E1E1E; color:#00FF90;")
        layout.addWidget(QLabel("📊 Bot Console Log:"))
        layout.addWidget(self.console_log)

        for text, callback in [
            ("▶ Start Trading Bot", self.start_bot),
            ("⏹ Stop Bot", self.stop_bot),
            ("🧠 Run Backtest", self.run_backtest)
        ]:
            btn = QPushButton(text)
            btn.clicked.connect(callback)
            layout.addWidget(btn)

        self.setCentralWidget(console_widget)

    @QtCore.Slot(str)
    def _log_to_console(self, message: str):
        timestamp = QtCore.QDateTime.currentDateTime().toString("hh:mm:ss")
        if self.console_log is not None:
            self.console_log.append(f"{timestamp} - {message}")

    # ============================================================
    # Bot Control
    # ============================================================
    def open_account(self, snapshot, *, signing_session=None):
        """A verified public account opens the original Home frame."""
        self.logout(show_login=False)
        self.account_id, self.network = snapshot.account_id, snapshot.network
        self.account_snapshot = snapshot
        from stellarbot_app.research import ResearchConfig
        config=WorkspacePreferences.from_controller(self).get("research_config")
        self.research_config=ResearchConfig(**config) if config else ResearchConfig()
        self.bot = self.bot_factory(self, snapshot=snapshot)
        self.server = self.bot.server
        if signing_session is not None:
            if signing_session.permits(self.network,self.account_id):
                self.signing_session=signing_session
            else:
                signing_session.revoke()
        self.server_msg = {"status": "STOPPED", "info": f"{self.network} · public account", "message": "Live signing not authorized", "error": ""}
        self.show_frame("Home")
        if not self.offline:
            self.bot.refresh_public_records()

    def signing_remaining(self):
        session=self.signing_session
        if session is None:
            return 0
        if not session.permits(self.network,self.account_id):
            self.revoke_signing()
            return 0
        return session.remaining()

    def manual_trading_ready(self):
        signer=self.signing_session
        return bool(self.bot is not None and not self.offline and not getattr(self,"_closing",False)
                    and signer is not None and signer.permits_manual_order(self.network,self.account_id))

    def authorize_manual_trading(self):
        """Enable signing for the currently connected wallet without replacing its workspace."""
        from PySide6.QtWidgets import QDialog
        from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError
        from src.modules.frames.trading_authorization import TradingAuthorizationDialog
        if (self.bot is None or self.offline or getattr(self,"_closing",False)
                or self.network not in PASSPHRASES or self._authorizing_trading):
            return False
        if self.manual_trading_ready():
            return True
        self.signing_remaining()  # retire an expired signer and stop its bot if necessary
        scope=(self.network,self.account_id)
        bot, previous, epoch=self.bot,self.signing_session,self._authorization_epoch
        snapshot=self.account_snapshot
        if snapshot is None or (snapshot.network,snapshot.account_id)!=scope:
            return False
        existing=bool(previous is not None and previous.permits(*scope))
        self._authorizing_trading=True
        dialog=None
        candidate=None
        try:
            dialog=TradingAuthorizationDialog(self,*scope,existing=existing)
            if dialog.exec()!=QDialog.DialogCode.Accepted or not dialog.approved:
                return False
            candidate=dialog.take_candidate()
            # An intervening logout, lock, account switch or signer change invalidates the grant.
            if (self.bot is not bot or self.offline or getattr(self,"_closing",False)
                    or (self.network,self.account_id)!=scope or self.signing_session is not previous
                    or self._authorization_epoch!=epoch):
                return False
            if existing:
                return previous.authorize_manual_orders(*scope)
            if candidate is None or not candidate.permits_manual_order(*scope):
                return False
            self.signing_session=candidate
            candidate=None  # the connected controller now owns the signer
            return True
        except WalletOperationError:
            return False
        finally:
            if candidate is not None:
                candidate.revoke()
            if dialog is not None:
                dialog.clear()
                dialog.deleteLater()
            self._authorizing_trading=False

    def revoke_signing(self):
        self._authorization_epoch+=1
        if self.signing_session is not None:
            self.signing_session.revoke()
            self.signing_session=None
            if self.bot is not None and self.bot.automation is not None:
                self.bot.stop()

    def logout(self, *, show_login=True):
        self.revoke_signing()
        if isinstance(getattr(self,"current_frame",None),login.Login):
            self.current_frame.revoke_pending_signing()
        if self.bot is not None:
            self.bot.close_session()
        self.bot = None
        self.server = None
        self.account_id = ""
        self.network = None
        self.account_snapshot = None
        from stellarbot_app.research import ResearchConfig
        self.research_config=ResearchConfig()
        if self.research_window is not None:
            retired = self.research_window
            self.research_window = None
            if retired.close():
                retired.deleteLater()
            else:
                # Cooperative cancellation is already requested by closeEvent.
                # Never destroy a widget that still owns a running QThreadPool.
                retired.hide()
                self._retired_research.append(retired)
                timer = QtCore.QTimer(retired)
                timer.setInterval(250)
                def finish():
                    if not retired._busy and retired.close():
                        timer.stop()
                        if retired in self._retired_research:
                            self._retired_research.remove(retired)
                        retired.deleteLater()
                timer.timeout.connect(finish)
                timer.start()
        if show_login:
            self.show_frame("Login")

    def start_bot(self):
        if self.bot is None:
            self.show_error("Sign in to your Stellar account first.")
            return
        assignment=WorkspacePreferences.from_controller(self).get('strategy_assignment')
        self.bot.start(assignment)

    def configure_automated_bot(self):
        if self.bot is None or self.offline or not self.signing_remaining():
            self.show_error("Enable local trading first, then separately authorize an automated bot.")
            return
        from src.modules.frames.bot_mandate_dialog import BotMandateDialog
        dialog=BotMandateDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def start_automated_bot(self, mandate):
        from src.modules.engine.bot_execution import BotExecutor
        from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
        from stellarbot_app.wallet_operations import WalletOperationError
        if self.bot is None or self.offline or not self.signing_remaining():
            raise WalletOperationError("No current local signing authorization.")
        bot, signer=self.bot,self.signing_session
        if (mandate.network,mandate.account)!=(self.network,self.account_id):
            raise WalletOperationError("Bot mandate account or network mismatch.")
        # New rule revisions are assigned after backtesting and bound to the mandate.
        assignment=WorkspacePreferences.from_controller(self).get("strategy_assignment")
        if assignment or mandate.strategy is not None:
            from stellarbot_app.research import validate_assignment
            if (not assignment or mandate.strategy!=validate_assignment(assignment)
                    or [mandate.base,mandate.quote]!=assignment["pair"]):
                raise WalletOperationError("Bot strategy or exact market differs from the saved assignment.")
        if mandate.expires>int(__import__("time").time())+self.signing_remaining():
            raise WalletOperationError("Mandate outlasts signing authorization.")
        if bot.running or (bot.thread and bot.thread.is_alive()):
            raise WalletOperationError("Stop the existing bot first.")
        if (mandate.network,mandate.account) in PendingOperationJournal():
            raise WalletOperationError("Reconcile the pending wallet transaction before starting the bot.")
        executor=BotExecutor(mandate,signer,lambda: self.bot is bot and self.signing_session is signer
            and (self.network,self.account_id)==(mandate.network,mandate.account)
            and not self.offline and not bot._stop_event.is_set(),journal_factory=PendingOperationJournal)
        bot.start_automation(executor)

    def stop_bot(self):
        if self.bot is not None:
            self.bot.stop()

    def remember_research_config(self,config):
        config.values()
        self.research_config=config
        return WorkspacePreferences.from_controller(self).set("research_config",dict(config.__dict__))

    def run_backtest(self):
        self.open_research()

    def open_research(self):
        from stellarbot_app.research_workspace import ResearchWorkspace
        if self.research_window is None:
            self.research_window = ResearchWorkspace(self)
            for key, value in self.research_config.__dict__.items():
                self.research_window.fields[key].setText(str(value))
        self.research_window.show()
        self.research_window.raise_()

    # ============================================================
    # Frame Management
    # ============================================================
    def show_frame(self, name: str):
        """Safely switch between frames."""
        frames = {
            "Login": login.Login,
            "Home": home.Home,
            "Preferences": preferences.Preferences,
            "Help": help.Help,
            "About": about.About,
        }
        frame_class = frames.get(name)
        if not frame_class:
            self.show_error(f"Unknown frame: {name}")
            return

        if name == "Home" and self.bot is None:
            name, frame_class = "Login", login.Login
        if self.current_frame:
            if isinstance(self.current_frame,login.Login):
                self.current_frame.revoke_pending_signing()
            old = self.takeCentralWidget()
            if old is not None:
                old.deleteLater()

        frame = frame_class(self, self)
        self.setCentralWidget(frame)
        self.current_frame = frame

        self.logger.info(f"Switched to frame: {name}")
        QtCore.QTimer.singleShot(0, frame.update)
        self.show()

    # ============================================================
    # Error & Exit
    # ============================================================
    def apply_appearance(self, appearance):
        if appearance not in ("dark","light"):
            return False
        self.setStyleSheet(desktop_style(appearance))
        return self.window_preferences.set("appearance",appearance)

    def show_error(self, msg: str):
        self.logger.error(msg)
        QtCore.QTimer.singleShot(0, lambda: QMessageBox.critical(self, "Error", msg))

    def closeEvent(self, event: QtGui.QCloseEvent):
        """Graceful shutdown."""
        self._closing = True
        geometry=self.normalGeometry() if self.isMaximized() else self.geometry()
        self.window_preferences.set("window_size",[geometry.width(),geometry.height()])
        self.window_preferences.set("window_position",[geometry.x(),geometry.y()])
        self.window_preferences.set("maximized",self.isMaximized())
        self.logger.info("Shutting down StellarBot...")
        try:
            self.logout(show_login=False)
            if self.db:
                self.db.close()
            if self.tray_icon:
                self.tray_icon.hide()
        except Exception:
            pass
        if any(view._busy for view in self._retired_research):
            event.ignore()
            return
        super().closeEvent(event)


# ============================================================
# Entry Point
# ============================================================


