"""Existing strategy frame, connected to the original SmartBot and research report."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton
from src.modules.frames.workspace_ui import style_layout, header, label, secondary, status_message
from stellarbot_app.workspace_preferences import WorkspacePreferences
from stellarbot_app.research import validate_assignment


class TradingStrategies(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller = controller
        layout = style_layout(self)
        header(layout,"SmartBot strategies","Create a named rule revision, backtest completed hourly candles, assign it, then authorize live execution.")
        layout.addWidget(label("MACD (12, 26, 9) + RSI (14)", "sectionTitle"))
        layout.addWidget(label("BUY: MACD above signal and RSI below 30. SELL research signal: MACD below signal and RSI above 70. Completed one-hour candles; exact issuer-qualified pairs."))
        self.assignment_label=label("No custom strategy assigned")
        layout.addWidget(self.assignment_label)
        self.clear_button=secondary("Clear assignment",self.clear_assignment)
        layout.addWidget(self.clear_button)
        self.status = label("Stopped","workspaceStatus")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.start_button = QPushButton("Start research bot")
        self.start_button.clicked.connect(self.start)
        self.stop_button = secondary("Stop research bot",self.stop)
        self.paper_button = secondary("Create / backtest / assign strategy",controller.open_research)
        for button in (self.start_button,self.stop_button,self.paper_button):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.automate_button=secondary("Authorize trading bot…",controller.configure_automated_bot)
        layout.addWidget(self.automate_button)
        layout.addWidget(label("Evidence from the latest paper experiment","sectionTitle"))
        self.performance = label("No experiment yet; historical returns and success rates are not invented.")
        layout.addWidget(self.performance)
        layout.addStretch()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()

    def start(self):
        try:
            self.controller.start_bot()
        except RuntimeError as exc:
            status_message(self.status,str(exc),"unavailable")
        self.refresh()

    def stop(self):
        self.controller.stop_bot()
        self.refresh()

    def clear_assignment(self):
        bot=self.controller.bot
        if bot and not bot.running and not (bot.thread and bot.thread.is_alive()):
            WorkspacePreferences.from_controller(self.controller).set("strategy_assignment",None)
        self.refresh()

    def refresh(self):
        bot=self.controller.bot
        running=bool(bot and bot.running)
        assignment=WorkspacePreferences.from_controller(self.controller).get("strategy_assignment")
        if assignment:
            spec=validate_assignment(assignment)
            self.assignment_label.setText(f"Assigned: {spec.name} · {spec.family} · {spec.revision[:12]} · {' / '.join(assignment['pair'])}")
        else:
            self.assignment_label.setText("No custom strategy assigned. Original MACD/RSI remains available.")
        self.clear_button.setEnabled(bool(assignment and bot and not running))
        self.start_button.setEnabled(bool(bot and not running))
        self.stop_button.setEnabled(running)
        self.automate_button.setEnabled(bool(bot and not running and not self.controller.offline and self.controller.signing_remaining()))
        state=self.controller.server_msg
        status_message(self.status,f"{state.get('status','STOPPED')} · {state.get('message','Research only')}",
                       "ready" if running else "idle")
        report=getattr(getattr(self.controller,"research_window",None),"report",None)
        if report:
            self.performance.setText(f"HYPOTHETICAL · {report['simulated_fill_count']} fills · Return fraction {report['return_fraction']} · Ending quote equity {report['ending_equity_quote']} · Dataset {report['dataset_sha256'][:12]}…")
        else:
            self.performance.setText("No validated experiment yet. Run a backtest to see results.")
