import pandas as pd
from pandas import DataFrame
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QPushButton, QFileDialog,
    QMessageBox, QFrame
)
from src.modules.frames.chart_canvas import MarketCanvas


class BarChart(QFrame):
    """
    📊 BarChart: OHLC bar chart widget with mplfinance for PySide6.
    Integrates seamlessly into your Charts dashboard and SmartBot data flow.
    """

    def __init__(self, parent=None, controller=None, df=None):
        super().__init__(parent)
        self.controller = controller
        self.bot = getattr(controller, "bot", None)
        self.canvas = None

        # Initialize and validate data
        self.df = DataFrame(df) if df is not None else pd.DataFrame()
        self._prepare_dataframe()

        # Build UI
        self._init_ui()

    # ------------------------------------------------------------------
    def _prepare_dataframe(self):
        """Ensure DataFrame is in valid OHLCV format."""
        try:
            if "Date" not in self.df.columns:
                raise ValueError("DataFrame missing 'Date' column")

            self.df["Date"] = pd.to_datetime(self.df["Date"], errors="coerce")
            self.df.dropna(subset=["Date"], inplace=True)
            self.df.set_index("Date", inplace=True)
            self.df.sort_index(inplace=True)
        except Exception as e:
            print(f"[BarChart] Data preparation error: {e}")
            self.df = pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    # ------------------------------------------------------------------
    def _init_ui(self):
        """Setup toolbar and chart area."""
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()

        # Buttons
        for text, slot in [
            ("➕ Add Chart", self.add_chart),
            ("❌ Remove Chart", self.remove_chart),
            ("🔄 Refresh Data", self.refresh_chart),
            ("💾 Save Chart", self.save_chart),
        ]:
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            toolbar.addWidget(btn)

        layout.addLayout(toolbar)

        # Initialize chart
        self.create_bar_chart()

    # ------------------------------------------------------------------
    def create_bar_chart(self):
        if self.canvas is None:
            self.canvas = MarketCanvas(self.df, "bar", self)
            self.layout().addWidget(self.canvas)
        else:
            self.canvas.set_frame(self.df)

    def add_chart(self):
        """Placeholder for multi-chart logic (handled by Charts container)."""
        print("[BarChart] Add chart clicked")

    def remove_chart(self):
        """Placeholder for removal logic."""
        print("[BarChart] Remove chart clicked")

    # ------------------------------------------------------------------
    def refresh_chart(self):
        self.create_bar_chart()

    def save_chart(self):
        if self.canvas:
            self.canvas.save_dialog()
