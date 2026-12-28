"""Original Dashboard, modernized in place with one account/session evidence model."""
from datetime import datetime
from decimal import Decimal
from PySide6 import QtCore, QtGui
from PySide6.QtWidgets import (
    QApplication, QFrame, QPushButton, QLabel, QVBoxLayout, QHBoxLayout,
    QGridLayout, QScrollArea, QWidget
)
from qrcode.main import QRCode
from stellarbot_app.research_workspace import EvidencePlot
from src.modules.frames.workspace_ui import style_layout, header, label, secondary, status_message


class Dashboard(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        canvas=QWidget()
        layout=style_layout(canvas)
        scroll.setWidget(canvas)
        outer.addWidget(scroll)
        header(layout,"Dashboard","Account overview, research bot and reproducible performance evidence.")
        strip=QGridLayout()
        self.metrics={}
        for i,(key,name) in enumerate([
            ("xlm","Observed native XLM"),("assets","Asset balances"),("ledger","Account last-modified ledger")
        ]):
            card=QFrame(objectName="card")
            card_layout=QVBoxLayout(card)
            card_layout.setContentsMargins(13,11,13,11)
            card_layout.addWidget(label(name))
            val=label("—","metric")
            card_layout.addWidget(val)
            self.metrics[key]=val
            strip.addWidget(card,0,i)
            strip.setColumnStretch(i,1)
        layout.addLayout(strip)
        self.lbl_account=label(controller.account_id)
        self.lbl_account.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.lbl_account)
        cards=QHBoxLayout()
        receive=QFrame(objectName="card")
        receive_layout=QVBoxLayout(receive)
        receive_layout.addWidget(label("Receive · public address","sectionTitle"))
        qr=QLabel()
        qr.setPixmap(self._generate_qr_pixmap(controller.account_id))
        qr.setAlignment(QtCore.Qt.AlignCenter)
        receive_layout.addWidget(qr)
        receive_layout.addWidget(label(f"{controller.network.upper()} · verify network before sending"))
        receive_layout.addWidget(secondary("Copy address",self.copy_address))
        cards.addWidget(receive,1)
        bot_card=QFrame(objectName="card")
        bot_layout=QVBoxLayout(bot_card)
        bot_layout.addWidget(label("SmartBot","sectionTitle"))
        self.lbl_status=label("STOPPED","workspaceChip")
        self.lbl_info=label("Public account observation")
        self.lbl_message=label("No signing authority")
        self.lbl_error=label("")
        self.lbl_time=label("")
        for widget in (self.lbl_status,self.lbl_info,self.lbl_message,self.lbl_error,self.lbl_time):
            bot_layout.addWidget(widget)
        bot_layout.addStretch()
        actions=QHBoxLayout()
        self.btn_start=QPushButton("Start research bot")
        self.btn_stop=secondary("Stop",self.stop_bot)
        self.btn_start.clicked.connect(self.start_bot)
        actions.addWidget(self.btn_start)
        actions.addWidget(self.btn_stop)
        self.btn_automate=secondary("Authorize trading bot…",controller.configure_automated_bot)
        bot_layout.addWidget(self.btn_automate)
        bot_layout.addLayout(actions)
        cards.addWidget(bot_card,2)
        layout.addLayout(cards)
        performance=QFrame(objectName="card")
        p=QVBoxLayout(performance)
        p.addWidget(label("Paper strategy performance","sectionTitle"))
        self.performance_status=label("No experiment run · no actual profit or win-rate claimed.")
        p.addWidget(self.performance_status)
        self.chart_view=EvidencePlot("Equity · hypothetical quote units","#69E8D1")
        p.addWidget(self.chart_view)
        p.addWidget(secondary("Open paper research",controller.open_research))
        layout.addWidget(performance,1)
        self._last_report=None
        self.timer=QtCore.QTimer(self)
        self.timer.timeout.connect(self._fetch_updates)
        self.timer.start(1000)
        self._fetch_updates()

    def copy_address(self):
        QApplication.clipboard().setText(self.controller.account_id)
        self.lbl_info.setText(f"Public {self.controller.network} address copied.")

    def start_bot(self):
        try:
            self.controller.start_bot()
        except RuntimeError as exc:
            self.controller.server_msg["error"]=str(exc)
        self._fetch_updates()

    def stop_bot(self):
        self.controller.stop_bot()
        self._fetch_updates()

    def _fetch_updates(self):
        if self.controller.bot is not self.bot:
            return
        obs=self.bot.records.get("balances")
        self.metrics["xlm"].setText(next((r["balance"] for r in obs.rows if r.get("asset_type")=="native"),"—"))
        self.metrics["assets"].setText(str(len(obs.rows)) if obs.state=="ready" else "—")
        snap=self.bot.snapshot
        self.metrics["ledger"].setText(str(snap.ledger) if snap else "—")
        self.lbl_time.setText(obs.description)
        msg=self.controller.server_msg.copy()
        self.lbl_status.setText(msg.get("status","STOPPED"))
        self.lbl_info.setText(f"{self.controller.network.upper()} · "+("authorized trading" if self.bot.automation else "research only"))
        self.lbl_message.setText(msg.get("message",""))
        self.lbl_error.setText(msg.get("error",""))
        running=self.bot.running
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.btn_automate.setEnabled(not running and not self.controller.offline and bool(self.controller.signing_remaining()))
        report=getattr(getattr(self.controller,"research_window",None),"report",None)
        if report is not self._last_report:
            self._last_report=report
            if report:
                self.performance_status.setText(f"HYPOTHETICAL · {report['simulated_fill_count']} fills · Return {Decimal(report['return_fraction'])*100:.4f}% · Drawdown {Decimal(report['max_drawdown_fraction'])*100:.4f}%")
                self.chart_view.set_series([(row["at"],Decimal(row["equity_quote"])) for row in report["equity_curve"]])
            else:
                self.performance_status.setText("No experiment run · no actual profit or win-rate claimed.")
                self.chart_view.set_series([])

    @staticmethod
    def _generate_qr_pixmap(data):
        qr=QRCode(version=1,box_size=8,border=4)
        qr.add_data(data)
        qr.make(fit=True)
        matrix=qr.get_matrix()
        size=len(matrix)
        pix=QtGui.QPixmap(size*5,size*5)
        pix.fill(QtGui.QColor("white"))
        painter=QtGui.QPainter(pix)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor("black"))
        for y,row in enumerate(matrix):
            for x,dark in enumerate(row):
                if dark:
                    painter.drawRect(x*5,y*5,5,5)
        painter.end()
        return pix.scaled(132,132,QtCore.Qt.KeepAspectRatio,QtCore.Qt.FastTransformation)
