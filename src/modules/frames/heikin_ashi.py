import pandas as pd
from PySide6.QtWidgets import QVBoxLayout, QFrame
from src.modules.frames.chart_canvas import MarketCanvas, ohlc_rows, transformed_rows


class HeikinAshi(QFrame):
    def __init__(self, parent=None, controller=None, df=None):
        super().__init__(parent)
        self.controller = controller
        self.df = pd.DataFrame(df)
        self.calculate_heikin_ashi()
        self.create_heikin_ashi_chart()

    def calculate_heikin_ashi(self):
        self.ha_rows = transformed_rows(ohlc_rows(self.df), "heikin-ashi")
        return self.ha_rows

    def create_heikin_ashi_chart(self):
        self.canvas = MarketCanvas(self.df, "heikin-ashi", self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3,3,3,3)
        layout.setSpacing(3)
        layout.addWidget(self.canvas)

    def refresh_chart(self):
        self.calculate_heikin_ashi()
        self.canvas.set_frame(self.df)
