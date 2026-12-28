import pandas as pd
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QFrame, QPushButton, QLabel, QLineEdit, QMessageBox
)
from src.modules.frames.chart_canvas import MarketCanvas
from stellar_sdk import Server, Asset, TransactionBuilder, Network


class DexTradingChart(QFrame):
    """📈 Stellar DEX chart with EMA/SMA, order-book heatmap & Buy/Sell buttons."""

    def __init__(self, parent=None, controller=None, pair=None):
        super().__init__(parent)
        self.controller = controller
        self.bot = getattr(controller, "bot", None)
        self.server = self.bot.server

        # Assets
        self.base_asset, self.counter_asset = pair or (Asset.native(), self.bot.buying)


        # Chart setup
        self.df = pd.DataFrame()
        self.canvas = MarketCanvas(self.df, "candle", self)

        # UI
        self._init_ui()
        self._refresh_data()
        self._setup_timer()

        # Interactivity


    # ------------------------------------------------------------------
    # 🧱 UI SETUP
    # ------------------------------------------------------------------
    def _init_ui(self):
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()

        self._add_button(toolbar, "🔄 Refresh", self._refresh_data)
        self._add_button(toolbar, "➕ Zoom In", lambda: self._zoom_chart(0.8))
        self._add_button(toolbar, "➖ Zoom Out", lambda: self._zoom_chart(1.2))
        self._add_button(toolbar, "💾 Save", self._save_chart)

        # --- Trade Controls ---
        self.amount_entry = QLineEdit()
        self.amount_entry.setPlaceholderText("Amount (XLM)")
        self.price_entry = QLineEdit()
        self.price_entry.setPlaceholderText("Price (USDC)")

        self.buy_btn = QPushButton("🟢 Buy")
        self.sell_btn = QPushButton("🔴 Sell")
        self.buy_btn.clicked.connect(lambda: self._execute_trade("buy"))
        self.sell_btn.clicked.connect(lambda: self._execute_trade("sell"))
        self.buy_btn.setEnabled(False)
        self.sell_btn.setEnabled(False)
        self.buy_btn.setToolTip("Wallet-authorized execution is not enabled.")
        self.sell_btn.setToolTip("Wallet-authorized execution is not enabled.")

        toolbar.addWidget(self.amount_entry)
        toolbar.addWidget(self.price_entry)
        toolbar.addWidget(self.buy_btn)
        toolbar.addWidget(self.sell_btn)

        self.status_label = QLabel("Status: Ready")
        toolbar.addWidget(self.status_label)

        layout.addLayout(toolbar)
        layout.addWidget(self.canvas)
        self.setLayout(layout)

    def _add_button(self, layout, text, callback):
        btn = QPushButton(text)
        btn.clicked.connect(callback)
        layout.addWidget(btn)

    # ------------------------------------------------------------------
    # ⏱ Auto Refresh
    # ------------------------------------------------------------------
    def _setup_timer(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_data)
        self.timer.start(30000)  # 30s

    # ------------------------------------------------------------------
    # 📊 Fetch Trades + Orderbook
    # ------------------------------------------------------------------
    def _refresh_data(self):
        try:
            if self.counter_asset is None:
                self.status_label.setText("Select an issuer-qualified market.")
                return
            self.status_label.setText("Fetching market data...")
            trades_call = (
                self.server.trades()
                .for_asset_pair(self.base_asset, self.counter_asset)
                .order(desc=True)
                .limit(200)
                .call()
            )
            records = trades_call.get("_embedded", {}).get("records", [])
            if not records:
                self.status_label.setText("⚠️ No trades available.")
                return
            data = []
            for r in records:
                ts = pd.to_datetime(r["ledger_close_time"])
                price = float(r["price"]["n"]) / float(r["price"]["d"])
                amount = float(r["base_amount"])
                data.append([ts, price, amount])

            df = pd.DataFrame(data, columns=["Date", "Price", "Volume"])
            df = df.set_index("Date").sort_index()
            ohlc = df["Price"].resample("5min").ohlc()
            ohlc["Volume"] = df["Volume"].resample("5min").sum()
            ohlc.dropna(inplace=True)

            # Indicators
            ohlc["EMA20"] = ohlc["close"].ewm(span=20).mean()
            ohlc["SMA50"] = ohlc["close"].rolling(window=50).mean()

            self.df = ohlc
            self._plot_chart()
            self.status_label.setText("Recent public trades — not complete candle history")
        except Exception as e:
            self.status_label.setText(f"❌ Fetch error: {e}")
            self.status_label.setStyleSheet("background-color: red")
            print(e)

    # ------------------------------------------------------------------
    # 🧮 Plot Chart + Heatmap
    # ------------------------------------------------------------------
    def _plot_chart(self):
        self.canvas.set_frame(self.df)

    # ------------------------------------------------------------------
    # 🛒 Execute Buy/Sell
    # ------------------------------------------------------------------
    def _execute_trade(self, side):
        self.status_label.setText("Wallet-authorized execution is not enabled.")

    # ------------------------------------------------------------------
    # 🔍 Zoom + Save
    # ------------------------------------------------------------------
    def _zoom_chart(self, factor):
        self.canvas.zoom(factor)

    def _save_chart(self):
        if self.canvas.save_dialog():
            self.status_label.setText("Chart saved.")

    def _on_scroll(self, event):
        self._zoom_chart(0.8 if event.button == "up" else 1.25)
