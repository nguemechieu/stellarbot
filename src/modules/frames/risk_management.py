"""Original risk workspace: real paper risk settings and actual research metrics."""
from decimal import Decimal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QFormLayout, QHBoxLayout, QLineEdit, QPushButton
from stellarbot_app.research import ResearchConfig, ResearchError
from src.modules.frames.workspace_ui import style_layout, header, label, status_message, secondary

LABELS = {
    "initial_cash":"Initial quote cash", "fee_bps":"Assumed fee (bps)",
    "slippage_bps":"Assumed slippage (bps)", "max_exposure":"Maximum exposure (fraction)",
    "drawdown_limit":"Drawdown circuit breaker (fraction)",
    "volume_participation":"Prior completed volume cap (fraction)"
}


class RiskManagement(QFrame):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        layout = style_layout(self)
        header(layout,"Risk management",
               "Funded-spot paper research limits · live execution cannot be enabled by changing these settings.")
        panel = QFrame(objectName="card")
        form = QFormLayout(panel)
        form.setContentsMargins(18,16,18,16)
        config = getattr(controller,"research_config", ResearchConfig())
        self.fields = {}
        for name, value in config.__dict__.items():
            entry = QLineEdit(str(value))
            entry.setMaxLength(32)
            self.fields[name] = entry
            form.addRow(LABELS[name], entry)
        layout.addWidget(panel)
        row = QHBoxLayout()
        self.save_button = QPushButton("Apply research limits")
        self.save_button.clicked.connect(self.save_settings)
        row.addWidget(self.save_button)
        row.addWidget(secondary("Open paper research", controller.open_research))
        row.addStretch()
        layout.addLayout(row)
        self.status = label("Settings apply to paper experiments only.", "workspaceStatus")
        layout.addWidget(self.status)
        layout.addWidget(label("Most recent paper experiment", "sectionTitle"))
        self.metrics = label("No validated experiment yet. Run paper research to calculate drawdown and costs.")
        layout.addWidget(self.metrics)
        self.portfolio_button = secondary("Portfolio exposure and risk…", self.open_portfolio_exposure)
        layout.addWidget(self.portfolio_button)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_metrics)
        self.timer.start(1500)

    def open_portfolio_exposure(self):
        from src.modules.frames.portfolio_exposure import PortfolioExposureDialog
        dialog = PortfolioExposureDialog(self, self.controller)
        dialog.exec()
        dialog.deleteLater()

    def save_settings(self):
        config = ResearchConfig(**{key:entry.text().strip() for key,entry in self.fields.items()})
        try:
            config.values()
        except ResearchError as exc:
            status_message(self.status,str(exc),"unavailable")
            return
        window = getattr(self.controller,"research_window",None)
        if window is not None and window._busy:
            status_message(self.status,"Finish or cancel the running experiment before changing settings.","unavailable")
            return
        remember=getattr(self.controller,"remember_research_config",None)
        stored=remember(config) if callable(remember) else False
        self.controller.research_config = config
        if window is not None:
            for key,value in config.__dict__.items():
                window.fields[key].setText(str(value))
        status_message(self.status,"Paper research limits applied and saved for this wallet." if stored else
                       "Paper research limits applied for this session.","ready")

    def update_metrics(self):
        view = getattr(self.controller, "research_window", None)
        report = getattr(view,"report",None)
        if not report:
            self.metrics.setText("No validated experiment yet. Run paper research to calculate drawdown and costs.")
            return
        self.metrics.setText("HYPOTHETICAL · Max drawdown: " + str(Decimal(report["max_drawdown_fraction"])*100) +
                             "% · Fees: " + report["transaction_cost_quote"] +
                             " quote units · " + str(report["simulated_fill_count"]) + " simulated fills")

