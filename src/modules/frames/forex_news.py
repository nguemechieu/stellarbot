"""Original Forex News workspace with multiple public headline providers."""
from datetime import datetime, timezone
from time import monotonic

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QTableWidget, QTableWidgetItem

from src.modules.frames.workspace_ui import LatestQuery, header, label, secondary, status_message, style_layout
from stellarbot_app.news import PROVIDERS, fetch_news, ordered_headlines


class ForexNews(QFrame):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self._cache = {}
        self._states = {}
        self._last_refresh = None
        self._last_request = None
        self._pending = False
        self.query = LatestQuery(self)
        self.query.ready.connect(self._on_news_fetched)
        self.main_layout = style_layout(self)
        header(self.main_layout, "Market news", "Stellar, crypto and monetary policy · source-linked headlines.")
        controls = QHBoxLayout()
        self.provider = QComboBox()
        self.provider.addItem("All providers", None)
        for key, name in PROVIDERS.items():
            self.provider.addItem(name, key)
        self.provider.currentIndexChanged.connect(self._refresh_ui)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter headlines, e.g. Stellar, USDC, XLM")
        self.search.textChanged.connect(self._refresh_ui)
        self.refresh_button = secondary("Refresh news", self.update_news)
        controls.addWidget(self.provider)
        controls.addWidget(self.search, 1)
        controls.addWidget(self.refresh_button)
        self.main_layout.addLayout(controls)
        self.provider_status = label("Provider availability pending")
        self.provider_status.setWordWrap(True)
        self.main_layout.addWidget(self.provider_status)
        self.status_label = label("Awaiting headlines", "workspaceStatus")
        self.main_layout.addWidget(self.status_label)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Published UTC", "Source", "Headline", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        self.table.cellDoubleClicked.connect(self._open_article)
        self.main_layout.addWidget(self.table, 1)
        self.main_layout.addWidget(label("Double-click a headline to open the publisher. Provider delays may apply."))
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(20 * 60 * 1000)
        self.update_timer.timeout.connect(self.update_news)
        self.update_timer.start()
        self.update_news()

    def update_news(self):
        if getattr(self.controller, "offline", False):
            status_message(self.status_label, "Offline mode · no news requests", "idle")
            return
        if self._pending:
            return
        if self._last_request is not None and monotonic()-self._last_request < 60:
            status_message(self.status_label, "Refresh limited to once per minute", "idle")
            return
        self._last_request = monotonic()
        self._pending = True
        self.refresh_button.setEnabled(False)
        status_message(self.status_label, "Refreshing provider headlines…", "loading")
        self.query.submit(fetch_news)

    def _on_news_fetched(self, results, error):
        self._pending = False
        self.refresh_button.setEnabled(True)
        if error or results is None:
            self._states = {provider: "Unavailable" for provider in PROVIDERS}
        else:
            self._last_refresh = datetime.now(timezone.utc)
            for result in results:
                self._states[result.provider] = result.state
                if result.state in ("Ready", "No headlines"):
                    self._cache[result.provider] = result.articles
                elif result.state in ("Disabled", "API key required"):
                    self._cache.pop(result.provider, None)
        self._refresh_ui()

    def _refresh_ui(self, *_):
        provider = self.provider.currentData()
        term = self.search.text().strip().casefold()
        items = ordered_headlines(a for key, articles in self._cache.items()
            if provider is None or provider == key for a in articles
            if not term or term in (a.title+" "+a.source).casefold())
        self.table.setRowCount(len(items))
        for index, article in enumerate(items):
            stale = self._states.get(article.provider) != "Ready"
            values = (article.published.strftime("%Y-%m-%d %H:%M") if article.published else "Unknown",
                      article.source, article.title, "Cached" if stale else "Observed")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 2:
                    item.setData(Qt.ItemDataRole.UserRole, article.url)
                self.table.setItem(index, column, item)
        self.table.resizeRowsToContents()
        self.provider_status.setText(" · ".join(f"{name}: {self._states.get(key, 'Pending')}" for key, name in PROVIDERS.items()))
        if self._pending:
            return
        if getattr(self.controller, "offline", False):
            return
        ready = any(state in ("Ready", "No headlines") for state in self._states.values())
        updated = self._last_refresh.strftime("%H:%M UTC") if self._last_refresh else "not completed"
        status_message(self.status_label, f"{len(items)} headlines · last provider refresh: {updated}",
                        "ready" if ready else "unavailable")

    def _open_article(self, row, _column):
        item = self.table.item(row, 2)
        if item:
            QDesktopServices.openUrl(QUrl(item.data(Qt.ItemDataRole.UserRole)))
