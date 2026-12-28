from __future__ import annotations

from functools import partial
from typing import Type

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTabWidget, QFrame, QMenuBar,
    QMessageBox, QStatusBar, QApplication, QLabel
)

from importlib import import_module

# The original frames remain in their original modules. Only the selected tab
# is imported, so an unavailable integration cannot prevent login.
FRAME_MODULES = {
    "Dashboard": ("dashboard", "Dashboard"),
    "Account Assets": ("assets_frame", "AssetsFrame"),
    "Market Assets": ("market_assets_frame", "MarketAssetsFrame"),
    "OrderBook": ("orderbook_frame", "OrderBookFrame"),
    "DexCharting": ("charts", "Charts"),
    "Risk Management": ("risk_management", "RiskManagement"),
    "Offers": ("offers", "Offers"),
    "Effects": ("effects_frame", "EffectsFrame"),
    "Transactions": ("transactions", "Transactions"),
    "History": ("order_history", "OrdersHistory"),
    "Analysis": ("trading_analytics_analytics", "TradingAnalysis"),
    "Forex News": ("forex_news", "ForexNews"),
    "Strategies": ("trading_strategies", "TradingStrategies"),
    "Liquidity Pool": ("liquidity_pool", "LiquidityPool"),
    "Payments": ("payments", "Payments"),
    "Ledger": ("ledger", "Ledger"),
}


class Home(QFrame):
    """🏠 Main StellarBot workspace — Menu + Tabs + Status bar."""

    def __init__(self, parent: QWidget | None, controller):
        super().__init__(parent)
        self.controller = controller
        self.logger = getattr(controller, "logger", None)

        self.menu_bar: QMenuBar | None = None
        self.tab_widget: QTabWidget | None = None
        self.status_bar: QStatusBar | None = None

        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._init_menu_bar(layout)
        self._init_tabs(layout)
        self._init_status_bar(layout)

    # ------------------------------------------------------------------ #
    #  MENU BAR
    # ------------------------------------------------------------------ #
    def _init_menu_bar(self, layout: QVBoxLayout) -> None:
        try:
            self.menu_bar = QMenuBar(self)
            self.menu_bar.setNativeMenuBar(False)

            file_menu = self.menu_bar.addMenu("&File")
            self._add_action(file_menu, "Open…", self.open_file, "document-open")
            self._add_action(file_menu, "Save…", self.save_file, "document-save")
            self._add_action(file_menu, "Log out", self.controller.logout)
            file_menu.addSeparator()
            self._add_action(file_menu, "Exit", self.close_application, "application-exit")

            self.menu_bar.addMenu("&Edit")
            tools = self.menu_bar.addMenu("&Tools")
            self._add_action(tools, "Paper Research", self.controller.open_research)
            self.menu_bar.addMenu("&View")
            settings = self.menu_bar.addMenu("&Settings")
            self._add_action(settings, "Preferences", lambda: self.controller.show_frame("Preferences"))

            help_menu = self.menu_bar.addMenu("&Help")
            self._add_action(help_menu, "About StellarBot", self.show_about, "help-about")

            layout.addWidget(self.menu_bar)
        except Exception as e:
            self._log_error("Error initializing menu bar", e)

    def _add_action(self, menu, name: str, func, icon_name: str | None = None) -> QAction:
        icon = QIcon.fromTheme(icon_name) if icon_name else QIcon()
        action = QAction(icon, name, self)
        action.triggered.connect(partial(self._safe_execute, func))
        menu.addAction(action)
        return action

    # ------------------------------------------------------------------ #
    #  TABS
    # ------------------------------------------------------------------ #
    def _init_tabs(self, layout: QVBoxLayout) -> None:
        try:
            self.tab_widget = QTabWidget(self)
            self.tab_widget.setTabPosition(QTabWidget.North)
            self.tab_widget.setMovable(True)
            self.tab_widget.setDocumentMode(True)
            self.tab_widget.setUsesScrollButtons(True)

            self.tab_frames = FRAME_MODULES.copy()
            # Create lazy-load placeholders
            for tab_name in self.tab_frames:
                placeholder = QLabel(f"⏳ Loading {tab_name}…")
                placeholder.setAlignment(Qt.AlignCenter)
                self.tab_widget.addTab(placeholder, tab_name)

            self.tab_widget.currentChanged.connect(self._on_tab_changed)
            layout.addWidget(self.tab_widget)
            self._on_tab_changed(0)
        except Exception as e:
            self._log_error("Error initializing tabs", e)

    def _on_tab_changed(self, index: int):
        """Lazy-load the actual frame when first selected."""
        try:
            if index < 0:
                return
            widget = self.tab_widget.widget(index)
            tab_name = self.tab_widget.tabText(index)

            if isinstance(widget, QLabel):  # not yet loaded
                spec = self.tab_frames.get(tab_name)
                if not spec:
                    self._log_error("Tab frame missing", tab_name)
                    return

                container = QWidget()
                layout = QVBoxLayout(container)
                layout.setContentsMargins(6, 6, 6, 6)
                layout.setSpacing(1)

                try:
                    module, name = spec
                    frame_class = getattr(import_module(f"src.modules.frames.{module}"), name)
                    frame = frame_class(container, self.controller)
                    if frame is None or not isinstance(frame, QWidget):
                        raise TypeError(f"{tab_name} did not return a QWidget instance")
                except Exception as fe:
                    if self.logger:
                        self.logger.warning("Frame %s unavailable: %s", tab_name, type(fe).__name__)
                    err_label = QLabel(f"{tab_name} could not load. Log out and reconnect to retry.")
                    err_label.setAlignment(Qt.AlignCenter)
                    layout.addWidget(err_label)
                    frame = None

                if frame:
                    layout.addWidget(frame)

                self.tab_widget.blockSignals(True)
                try:
                    self.tab_widget.removeTab(index)
                    self.tab_widget.insertTab(index, container, tab_name)
                    self.tab_widget.setCurrentIndex(index)
                finally:
                    self.tab_widget.blockSignals(False)
                widget.deleteLater()
                if self.logger and frame is not None:
                    self.logger.info(f"Loaded {tab_name} tab.")
        except Exception as e:
            self._log_error("Error loading tab", e)

    # ------------------------------------------------------------------ #
    #  STATUS BAR
    # ------------------------------------------------------------------ #
    def _init_status_bar(self, layout: QVBoxLayout) -> None:
        try:
            self.status_bar = QStatusBar(self)
            self.status_bar.showMessage(f"Welcome to StellarBot · {self.controller.network} · read-only account session")

            timer = QTimer(self)
            timer.timeout.connect(
                lambda: self.status_bar.showMessage(
                    f"{self.controller.network} · public observation · no signing authority"
                )
            )
            timer.start(30000)

            layout.addWidget(self.status_bar)
        except Exception as e:
            self._log_error("Error initializing status bar", e)

    # ------------------------------------------------------------------ #
    #  ACTIONS
    # ------------------------------------------------------------------ #
    def open_file(self):
        self.status_bar.showMessage("📂 Opening file...")
        QMessageBox.information(self, "Open File", "File loading coming soon.")

    def save_file(self):
        self.status_bar.showMessage("💾 Saving file...")
        QMessageBox.information(self, "Save File", "Save feature coming soon.")

    def close_application(self):
        self.status_bar.showMessage("🚪 Exiting StellarBot...")
        QMessageBox.information(self, "Exit", "Application will close now.")
        if hasattr(self.controller, "close"):
            self.controller.close()
        else:
            QApplication.quit()

    def show_about(self):
        QMessageBox.about(
            self,
            "About StellarBot",
            "✨ StellarBot v2.1\nAI-driven trading and analytics platform.\n© 2025 Sopotek Technologies.",
        )

    # ------------------------------------------------------------------ #
    #  HELPERS
    # ------------------------------------------------------------------ #
    def _safe_execute(self, func):
        try:
            func()
        except Exception as e:
            self._log_error(f"Error executing {func.__name__}", e)

    def _log_error(self, message: str, exception: Exception):
        if self.logger:
            self.logger.error(f"{message}: {exception}", exc_info=True)
        QMessageBox.critical(self, "Error", f"{message}\n{exception}")

