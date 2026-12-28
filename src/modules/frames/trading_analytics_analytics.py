"""Original Analysis frame: actual SmartBot research observations, no fabricated prices."""
from src.modules.frames.workspace_ui import RecordPanel, secondary


class TradingAnalysis(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Market analysis",
            subtitle="Versioned SmartBot MACD/RSI observations · completed candles only; signals are research, not orders.",
            resource="analysis", columns=[
                ("Market",lambda r:r.get("market_label",r.get("market")),lambda r:r.get("market")), ("Last completed close",lambda r:r.get("price")),
                ("RSI",lambda r:r.get("rsi")), ("MACD",lambda r:r.get("macd")),
                ("Research signal",lambda r:r.get("signal")), ("Observed at",lambda r:r.get("observed_at")),
            ])
        action = secondary("Open paper research", controller.open_research)
        self.layout_body.insertWidget(2, action)
        self.intelligence_button = secondary("Technical analysis & recent trades…", self.open_intelligence)
        self.layout_body.insertWidget(3, self.intelligence_button)

    def open_intelligence(self):
        if self.controller.bot is not self.bot:
            return
        from stellarbot_app.market_watchlist import terminal_pairs
        from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
        dialog = MarketIntelligenceDialog(self, self.controller, terminal_pairs(self.bot._create_trading_pairs()))
        dialog.exec()
        dialog.deleteLater()

    def load_analysis_data(self):
        self.populate_table()
