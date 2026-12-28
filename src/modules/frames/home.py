from __future__ import annotations

from functools import partial
from typing import Type

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTabWidget, QFrame, QMenuBar,
    QMessageBox, QStatusBar, QApplication, QLabel, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton
)

from importlib import import_module
from stellarbot_app.brand import brand_icon
from src.modules.frames.workspace_ui import label, secondary
from stellarbot_app.workspace_preferences import WorkspacePreferences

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
        self.preferences=WorkspacePreferences.from_controller(controller)
        self.scope=(controller.network,controller.account_id)
        self.bot=controller.bot
        self.logger = getattr(controller, "logger", None)

        self.menu_bar: QMenuBar | None = None
        self.tab_widget: QTabWidget | None = None
        self.status_bar: QStatusBar | None = None

        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.setObjectName("workspaceBackdrop")
        self._init_menu_bar(layout)
        self._init_header(layout)
        self._init_tabs(layout)
        self._init_status_bar(layout)
        self.data_timer=QTimer(self)
        self.data_timer.timeout.connect(self._refresh_activity)
        self.data_timer.start(30000)

    def _init_header(self, layout):
        bar=QFrame(objectName="workspaceHeader")
        rows=QVBoxLayout(bar)
        rows.setContentsMargins(8,4,8,4)
        rows.setSpacing(3)
        bar.setStyleSheet("""
            QPushButton { padding:4px 8px; min-height:19px; }
            QLabel#workspaceChip { padding:3px 6px; }
        """)
        row=QHBoxLayout()
        rows.addLayout(row)
        logo=QLabel()
        logo.setPixmap(brand_icon().pixmap(28,28))
        row.addWidget(logo)
        identity=QVBoxLayout()
        identity.setSpacing(1)
        identity.addWidget(label("StellarBot", "sectionTitle"))
        identity.addWidget(label("Stellar trading workstation"))
        row.addLayout(identity)
        row.addStretch()
        account=self.controller.account_id
        account_label=label(f"{account[:8]}…{account[-6:]}", "workspaceChip")
        account_label.setToolTip(account)
        row.addWidget(account_label)
        self.signing_state=label(f"{(self.controller.network or 'disconnected').upper()} · PUBLIC SESSION", "workspaceChip")
        row.addWidget(self.signing_state)
        self.nav_toggle=secondary("Hide navigation",self._toggle_terminal_navigation)
        self.nav_toggle.setAccessibleName("Toggle terminal navigation")
        self.nav_toggle.setToolTip("Hide or restore the sidebar to maximize chart space")
        self.nav_toggle.hide()
        row.addWidget(self.nav_toggle)
        row.addWidget(secondary("Refresh", self._refresh_activity))
        row.addWidget(secondary("Log out", self.controller.logout))
        controls=QHBoxLayout()
        rows.addLayout(controls)
        self.connection_state=label("Awaiting account observation","workspaceChip")
        self.connection_state.setAccessibleName("Account provider observation")
        self.portfolio_state=label("Native balance unavailable","workspaceChip")
        self.portfolio_state.setAccessibleName("Observed native balance")
        controls.addWidget(self.connection_state)
        controls.addWidget(self.portfolio_state)
        controls.addStretch()
        self.enable_trading=secondary("Enable trading",self._enable_trading)
        controls.addWidget(self.enable_trading)
        self.lock_signing=secondary("Lock signing",self._lock_signing)
        controls.addWidget(self.lock_signing)
        self.signing_timer=QTimer(self)
        self.signing_timer.timeout.connect(self._update_signing_state)
        self.signing_timer.start(1000)
        self._update_signing_state()
        self.stop_button=QPushButton("Stop bot")
        self.stop_button.setProperty("emergency",True)
        self.stop_button.setToolTip("Request bot stop. Already-submitted orders are not cancelled.")
        self.stop_button.clicked.connect(self._stop_bot)
        controls.addWidget(self.stop_button)
        self._update_observation()
        layout.addWidget(bar)

    def _stop_bot(self):
        if self.controller.bot is not self.bot:
            return
        self.controller.stop_bot()
        self._update_observation()

    def _update_observation(self):
        if self.controller.bot is not self.bot:
            return
        obs=self.bot.records.get("balances")
        state=obs.state
        if self.controller.offline:
            connection="Offline fixture · no live connection"
        else:
            connection={"ready":"Account observed","loading":"Refreshing account",
                        "unavailable":"Account unavailable"}.get(state,"Awaiting observation")
        self.connection_state.setText(connection)
        self.connection_state.setToolTip(obs.description)
        native=next((r.get("balance") for r in obs.rows if r.get("asset_type")=="native"),None)
        self.portfolio_state.setText(f"Observed XLM {native}" if state=="ready" and native is not None else "Native balance unavailable")
        self.portfolio_state.setToolTip("Native asset observation only; not total portfolio value or spendable balance.")
        if hasattr(self,"stop_button"):
            self.stop_button.setEnabled(bool(self.bot.running or (self.bot.thread and self.bot.thread.is_alive())))

    def _enable_trading(self):
        self.controller.authorize_manual_trading()
        self._update_signing_state()

    def _lock_signing(self):
        self.controller.revoke_signing()
        self._update_signing_state()

    def _update_signing_state(self):
        remaining=self.controller.signing_remaining()
        ready=self.controller.manual_trading_ready()
        network=(self.controller.network or "disconnected").upper()
        self.signing_state.setText(f"{network} · {'TRADING' if ready else 'SIGNING'} {remaining//60:02d}:{remaining%60:02d}"
                                   if remaining else f"{network} · WATCH-ONLY")
        self.enable_trading.setVisible(not ready)
        self.enable_trading.setEnabled(bool(self.controller.bot is not None and not self.controller.offline))
        self.lock_signing.setVisible(bool(remaining))
        self._update_observation()

    def _refresh_activity(self):
        if self.controller.bot is not None and not self.controller.offline:
            self.controller.bot.refresh_public_records()


    # ------------------------------------------------------------------ #
    #  MENU BAR
    # ------------------------------------------------------------------ #
    def _init_menu_bar(self, layout: QVBoxLayout) -> None:
        try:
            self.menu_bar = QMenuBar(self)
            self.menu_bar.setNativeMenuBar(False)

            file_menu = self.menu_bar.addMenu("&File")
            self._add_action(file_menu, "Open paper research", self.controller.open_research, "document-open")
            self._add_action(file_menu, "Log out", self.controller.logout)
            file_menu.addSeparator()
            self._add_action(file_menu, "Exit", self.close_application, "application-exit")

            tools = self.menu_bar.addMenu("&Tools")
            self._add_action(tools, "Paper Research", self.controller.open_research).setShortcut(QKeySequence("Ctrl+4"))
            self._add_action(tools, "Soroban Studio", self._open_soroban_studio).setShortcut(QKeySequence("Ctrl+5"))
            view = self.menu_bar.addMenu("&View")
            self._add_action(view, "Refresh public records", self._refresh_activity).setShortcut(QKeySequence("Ctrl+R"))
            self._add_action(view, "Focus navigation", self._focus_navigation).setShortcut(QKeySequence("Ctrl+L"))
            self._add_action(view, "Trading terminal", lambda: self._open_page("DexCharting")).setShortcut(QKeySequence("Ctrl+1"))
            self._add_action(view, "Portfolio", lambda: self._open_page("Account Assets")).setShortcut(QKeySequence("Ctrl+2"))
            self._add_action(view, "Automation", lambda: self._open_page("Dashboard")).setShortcut(QKeySequence("Ctrl+3"))
            settings = self.menu_bar.addMenu("&Settings")
            self._add_action(settings, "Preferences", lambda: self.controller.show_frame("Preferences")).setShortcut(QKeySequence("Ctrl+6"))

            help_menu = self.menu_bar.addMenu("&Help")
            self._add_action(help_menu, "Help & security", lambda: self.controller.show_frame("Help"))
            self._add_action(help_menu, "About StellarBot", lambda: self.controller.show_frame("About"), "help-about")

            layout.addWidget(self.menu_bar)
        except Exception as e:
            self._log_error("Error initializing menu bar", e)

    def _open_soroban_studio(self):
        from src.modules.frames.soroban_studio import SorobanStudio
        dialog = SorobanStudio(self)
        dialog.exec()
        dialog.deleteLater()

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
            self.tab_widget.setMovable(False)
            self.tab_widget.setDocumentMode(True)
            self.tab_widget.setUsesScrollButtons(True)

            self.tab_frames = FRAME_MODULES.copy()
            # Create lazy-load placeholders
            for tab_name in self.tab_frames:
                placeholder = QLabel(f"⏳ Loading {tab_name}…")
                placeholder.setAlignment(Qt.AlignCenter)
                self.tab_widget.addTab(placeholder, tab_name)

            self.tab_widget.currentChanged.connect(self._on_tab_changed)
            self.tab_widget.tabBar().hide()
            body=QHBoxLayout()
            body.setContentsMargins(10,10,10,4)
            body.setSpacing(12)
            nav_frame=QFrame(objectName="workspaceNav")
            self.nav_frame=nav_frame
            nav_frame.setStyleSheet("QPushButton { padding:4px 8px; min-height:19px; }")
            nav_layout=QVBoxLayout(nav_frame)
            nav_layout.setContentsMargins(5,6,5,6)
            nav_layout.addWidget(label("WORKSPACE", "workspaceGroup"))
            self.navigation=QListWidget(objectName="workspaceNavigation")
            self.navigation.setMinimumWidth(168)
            self.navigation.setMaximumWidth(202)
            self.navigation.setAccessibleName("StellarBot workspace navigation")
            groups = {
                "TRADING": ["DexCharting","OrderBook","Market Assets","Offers","History"],
                "PORTFOLIO": ["Account Assets","Liquidity Pool","Risk Management"],
                "AUTOMATION": ["Dashboard","Strategies"],
                "RESEARCH": ["Analysis","Forex News"],
                "ACTIVITY": ["Transactions","Payments","Effects","Ledger"],
            }
            self.nav_items={}
            names=list(self.tab_frames)
            for group, pages in groups.items():
                section=QListWidgetItem(group)
                section.setFlags(Qt.NoItemFlags)
                self.navigation.addItem(section)
                for page in pages:
                    item=QListWidgetItem({"OrderBook":"Order book","DexCharting":"DEX terminal","Forex News":"Market news"}.get(page,page))
                    index=names.index(page)
                    item.setData(Qt.UserRole,index)
                    self.navigation.addItem(item)
                    self.nav_items[index]=item
            self.navigation.currentItemChanged.connect(self._navigation_changed)
            nav_layout.addWidget(self.navigation,1)
            nav_layout.addWidget(label("TOOLS","workspaceGroup"))
            for title, callback in (("Paper research · Ctrl+4",self.controller.open_research),
                                    ("Soroban Studio · Ctrl+5",self._open_soroban_studio),
                                    ("Settings · Ctrl+6",lambda: self.controller.show_frame("Preferences"))):
                nav_layout.addWidget(secondary(title,callback))
            body.addWidget(nav_frame)
            body.addWidget(self.tab_widget,1)
            layout.addLayout(body,1)
            preferred=self.preferences.get("workspace","Dashboard")
            index=names.index(preferred) if preferred in names else 0
            self.tab_widget.blockSignals(True)
            self.tab_widget.setCurrentIndex(index)
            self.tab_widget.blockSignals(False)
            self.navigation.blockSignals(True)
            self.navigation.setCurrentItem(self.nav_items[index])
            self.navigation.blockSignals(False)
            self._on_tab_changed(index)
        except Exception as e:
            self._log_error("Error initializing tabs", e)

    def _apply_terminal_navigation(self):
        terminal=self.tab_widget.tabText(self.tab_widget.currentIndex())=="DexCharting"
        collapsed=terminal and self.preferences.get("terminal_nav_collapsed",False)
        self.nav_frame.setVisible(not collapsed)
        self.nav_toggle.setVisible(terminal)
        self.nav_toggle.setText("Show navigation" if collapsed else "Hide navigation")

    def _toggle_terminal_navigation(self):
        if (self.tab_widget.tabText(self.tab_widget.currentIndex())!="DexCharting"
                or self.controller.bot is not self.bot
                or (self.controller.network,self.controller.account_id)!=self.scope):
            return
        self.preferences.set("terminal_nav_collapsed",not self.nav_frame.isHidden())
        self._apply_terminal_navigation()

    def _focus_navigation(self):
        if self.nav_frame.isHidden():
            self._toggle_terminal_navigation()
        self.navigation.setFocus()

    def _open_page(self,name):
        if name in self.tab_frames:
            self.tab_widget.setCurrentIndex(list(self.tab_frames).index(name))

    def _navigation_changed(self, item, _previous):
        if item is None:
            return
        index=item.data(Qt.UserRole)
        if isinstance(index,int):
            self.tab_widget.setCurrentIndex(index)

    def _on_tab_changed(self, index: int):
        """Lazy-load the actual frame when first selected."""
        try:
            if index < 0:
                return
            if hasattr(self,"nav_items") and index in self.nav_items:
                self.navigation.blockSignals(True)
                self.navigation.setCurrentItem(self.nav_items[index])
                self.navigation.blockSignals(False)
            widget = self.tab_widget.widget(index)
            tab_name = self.tab_widget.tabText(index)
            self._apply_terminal_navigation()
            if self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==self.scope:
                self.preferences.set("workspace",tab_name)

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
                    err_label = QLabel(f"{tab_name} could not load.")
                    retry=secondary("Retry", lambda idx=index: self._retry_tab(idx))
                    layout.addWidget(retry)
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

    def _retry_tab(self,index):
        current=self.tab_widget.widget(index)
        name=self.tab_widget.tabText(index)
        self.tab_widget.blockSignals(True)
        self.tab_widget.removeTab(index)
        self.tab_widget.insertTab(index,QLabel("Loading…"),name)
        self.tab_widget.setCurrentIndex(index)
        self.tab_widget.blockSignals(False)
        current.deleteLater()
        self._on_tab_changed(index)

    # ------------------------------------------------------------------ #
    #  STATUS BAR
    # ------------------------------------------------------------------ #
    def _init_status_bar(self, layout: QVBoxLayout) -> None:
        try:
            self.status_bar = QStatusBar(self)
            self.status_bar.showMessage(f"Welcome to StellarBot · {self.controller.network} · read-only account session")

            self.status_bar.showMessage("Account observation is not proof of spendability. Signing authority is shown above.")

            layout.addWidget(self.status_bar)
        except Exception as e:
            self._log_error("Error initializing status bar", e)

    # ------------------------------------------------------------------ #
    #  ACTIONS
    # ------------------------------------------------------------------ #
    def close_application(self):
        self.status_bar.showMessage("🚪 Exiting StellarBot...")

        if hasattr(self.controller, "close"):
            self.controller.close()
        else:
            QApplication.quit()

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



