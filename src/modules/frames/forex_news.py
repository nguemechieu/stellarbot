import os
import requests
from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import QTimer, QRunnable, QThreadPool, Slot
from PySide6.QtWidgets import QFrame, QVBoxLayout, QLabel

import logging
logger = logging.getLogger(__name__)
from src.modules.frames.workspace_ui import WORKSPACE_STYLE, header, label, secondary, status_message


# ----------------------------------------------------------------------
# 🧵 Background Worker for Fetching News
# ----------------------------------------------------------------------
class NewsSignals(QtCore.QObject):
    finished = QtCore.Signal(object)


class NewsFetcher(QRunnable):
    """Runs the news API call in a background thread."""

    def __init__(self, callback):
        super().__init__()
        self.signals = NewsSignals()
        self.signals.finished.connect(callback)
        self.api_key = os.environ.get("STELLARBOT_NEWSDATA_API_KEY", "")  # replace with your NewsData.io API key
        self.endpoint = f"https://newsdata.io/api/1/news?apikey={self.api_key}&q=forex%20market&language=en"

    def run(self):
        """Fetch forex news in background."""
        if not self.api_key:
            return
        try:
            response = requests.get(self.endpoint, timeout=10, allow_redirects=False)
            if response.status_code == 200:
                data = response.json()
                articles = [
                    {
                        "title": a.get("title", "No Title"),
                        "source": a.get("source_id", "Unknown"),
                        "time": a.get("pubDate", "—"),
                    }
                    for a in data.get("results", [])[:10]
                ]
                self.signals.finished.emit(articles)
            else:
                logger.error(f"❌ News API error: {response.status_code}")
                self.signals.finished.emit([])
        except Exception as e:
            logger.error("News request failed")
            self.signals.finished.emit([])


# ----------------------------------------------------------------------
# 📰 Forex News Dashboard
# ----------------------------------------------------------------------
class ForexNews(QFrame):
    """Live Forex News display panel with background API refresh."""

    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.logger = getattr(controller, "logger", logger)
        self.bot = getattr(controller, "bot", None)
        self.thread_pool = QThreadPool.globalInstance()
        self.news_data = []
        self._pending = False

        # Styling and layout
        self.setWindowTitle("Forex News")
        self.setObjectName("workspaceBackdrop")

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(20, 18, 20, 18)
        self.main_layout.setSpacing(6)

        header(self.main_layout,"Market news","Provider-sourced headlines · no generated trading recommendations.")
        self.main_layout.addWidget(secondary("Refresh news",self.update_news))

        self.status_label = label("Fetching latest news…","workspaceStatus")
        self.main_layout.addWidget(self.status_label)

        self.news_labels = []

        # Timer setup (auto refresh every 2 minutes)
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(120_000)
        self.update_timer.timeout.connect(self.update_news)
        self.update_timer.start()

        # Initial fetch
        self.update_news()

    # ------------------------------------------------------------------
    # 🔄 News Fetching
    # ------------------------------------------------------------------
    def update_news(self):
        """Trigger background news fetch."""
        if getattr(self.controller, "offline", False) or not os.environ.get("STELLARBOT_NEWSDATA_API_KEY"):
            self.status_label.setText("News provider not configured.")
            return
        if self._pending:
            return
        self._pending=True
        status_message(self.status_label,"Refreshing provider headlines…","loading")
        fetcher = NewsFetcher(self._on_news_fetched)
        self.thread_pool.start(fetcher)

    @Slot(object)
    def _on_news_fetched(self, articles):
        """Callback after background fetch."""
        self._pending=False
        if not articles:
            # fallback to controller.bot.news_data if API failed
            self.logger.warning("⚠️ No news from API, using cached bot data.")
            self.news_data = getattr(self.bot, "news_data", [])
            if not self.news_data:
                self.status_label.setText("⚠️ No news available.")
                return
        else:
            self.news_data = articles
            self.logger.info(f"✅ Loaded {len(articles)} forex news articles.")
            self.status_label.setText("✅ News updated successfully!")

        self._refresh_ui()

    # ------------------------------------------------------------------
    # 🧱 UI Refresh
    # ------------------------------------------------------------------
    def _refresh_ui(self):
        """Rebuild visible news list."""
        # Clear old labels
        for lbl in self.news_labels:
            self.main_layout.removeWidget(lbl)
            lbl.deleteLater()
        self.news_labels.clear()

        # Display updated news
        for news in self.news_data[:10]:
            title = news.get("title", "Untitled")
            source = news.get("source", "Unknown")
            time_str = news.get("time", "—")

            lbl = label(f"{title}\n{time_str} | {source}")
            lbl.setWordWrap(True)
            lbl.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
            lbl.setStyleSheet("background:#142337; border:1px solid #31465D; border-radius:8px; padding:12px;")
            self.main_layout.addWidget(lbl)
            self.news_labels.append(lbl)


