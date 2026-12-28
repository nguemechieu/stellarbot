"""Execution monitoring inside the existing StellarBot Activity workspace."""
from datetime import datetime, timezone

from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (
    QApplication,QDialog,QHBoxLayout,QVBoxLayout,QTableWidget,QTableWidgetItem,
    QHeaderView,QAbstractItemView,QPushButton,
)

from src.modules.frames.workspace_ui import LatestQuery,header,label,secondary,status_message
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from stellarbot_app.execution_monitor import ExecutionEvidence, observe_execution
from stellarbot_app.wallet_operations import WalletOperationError

INTENT_TEXT={
    "EXPORTED_UNSIGNED":"Unsigned XDR exported · submission not proven",
    "SUBMISSION_REQUESTED":"Explicit submission requested · ledger confirmation required",
    "CHECK_ONLY":"Hash registered for reconciliation",
    "UNKNOWN":"Origin not recorded · no submission inferred",
}


class ExecutionMonitorDialog(QDialog):
    def __init__(self,parent,controller,*,journal=None,reader=observe_execution):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.key=(controller.network,controller.account_id)
        self.journal=journal if journal is not None else PendingOperationJournal()
        self.reader=reader
        self.pending=None
        self.running=False
        self.busy=False
        self.closed=False
        self.setWindowTitle("StellarBot · Execution monitor")
        self.resize(980,650)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(12)
        header(layout,"Execution monitor",
               f"{self.key[0].upper()} · {self.key[1]} · read-only ledger evidence; no order submission.")
        self.current=label("Reading local pending journal…","workspaceStatus")
        layout.addWidget(self.current)
        self.pending_hash=label("No pending hash")
        self.pending_hash.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.pending_hash)
        self.details=label("A successful transaction is not proof of a filled offer.")
        layout.addWidget(self.details)
        buttons=QHBoxLayout()
        self.toggle=QPushButton("Start monitoring")
        self.toggle.clicked.connect(self.toggle_monitoring)
        self.check=secondary("Check now",self.check_now)
        self.copy=secondary("Copy pending hash",self.copy_hash)
        for button in (self.toggle,self.check,self.copy):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(secondary("Close",self.reject))
        layout.addLayout(buttons)
        layout.addWidget(label("Last local observations · exact account and network","sectionTitle"))
        self.table=QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(["Transaction","Operation / intent","Ledger state","Ledger","Operations","Fee (stroops)","Observed at UTC"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setDefaultSectionSize(148)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table,1)
        self.history_status=label("Local journal observations are not independent settlement or fill evidence.")
        layout.addWidget(self.history_status)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self.timer=QTimer(self)
        self.timer.setInterval(12000)
        self.timer.timeout.connect(self._tick)
        self._reload()
        if self.pending and self._current():
            self.toggle_monitoring()

    def _current(self):
        return (not self.closed and not getattr(self.controller,"offline",False)
                and self.controller.bot is self.bot
                and (self.controller.network,self.controller.account_id)==self.key)

    def _reload(self):
        try:
            self.pending=self.journal[self.key] if self.key in self.journal else None
            rows=self.journal.history(self.key)
            self.table.setRowCount(len(rows))
            for i,row in enumerate(rows):
                meta=self.journal.intent_for(self.key,row.tx_hash)
                values=(row.tx_hash,f"{meta['kind']} · {meta['intent']}",row.state,
                        row.ledger,row.operation_count,row.fee_stroops,row.observed_at)
                for j,value in enumerate(values):
                    item=QTableWidgetItem("—" if value is None else str(value))
                    item.setToolTip(item.text())
                    self.table.setItem(i,j,item)
            self.history_status.setText(f"{len(rows)} most recent local observations · no signed XDR stored")
            if self.pending:
                digest,expiry=self.pending
                self.pending_hash.setText(digest)
                intent=INTENT_TEXT[self.journal.intent(self.key)]
                deadline=datetime.fromtimestamp(expiry,timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                previous=self.journal.evidence(self.key,digest)
                status_message(self.current,intent+" · expires "+deadline,"loading")
                self.details.setText(previous.detail if previous else "Awaiting a verified ledger observation.")
            else:
                self.pending_hash.setText("No pending transaction")
                status_message(self.current,"No unresolved reviewed transaction for this account.","ready")
                self.details.setText("Transactions confirmed on ledger are not necessarily filled orders.")
        except (WalletOperationError,ValueError,OverflowError,TypeError):
            self.pending=None
            status_message(self.current,"Local execution journal unavailable or invalid; reconcile independently.","unavailable")
            self.details.setText("No pending status or retry permission can be inferred.")
        self.copy.setEnabled(self.pending is not None)
        self.check.setEnabled(self._current() and self.pending is not None and not self.busy)
        self.toggle.setEnabled(self._current() and (self.pending is not None or self.running))

    def copy_hash(self):
        if self.pending:
            QApplication.clipboard().setText(self.pending[0])

    def toggle_monitoring(self):
        if self.running:
            self.running=False
            self.timer.stop()
            self.toggle.setText("Start monitoring")
            return
        if not self._current() or not self.pending:
            return
        self.running=True
        self.toggle.setText("Pause monitoring")
        self.timer.start()
        self.check_now()

    def _tick(self):
        if not self._current():
            self.running=False
            self.timer.stop()
            status_message(self.current,"Account session changed; monitoring stopped.","unavailable")
            self.toggle.setEnabled(False)
            self.check.setEnabled(False)
            return
        if self.busy:
            return
        self._reload()
        if self.pending:
            self.check_now()
        else:
            self.running=False
            self.timer.stop()
            self.toggle.setText("Start monitoring")
            self.toggle.setEnabled(False)

    def check_now(self):
        if not self._current() or self.busy:
            return
        self._reload()
        if not self.pending:
            return
        self.busy=True
        self.check.setEnabled(False)
        network,account=self.key
        digest,expires=self.pending
        reader=self.reader
        status_message(self.current,"Checking exact transaction against selected ledger…","loading")
        self.query.submit(lambda:reader(network,account,digest,expires))

    def _complete(self,value,error):
        self.busy=False
        if not self._current():
            return
        if error or not isinstance(value,ExecutionEvidence):
            status_message(self.current,"Provider unavailable; do not resubmit.","unavailable")
            self.check.setEnabled(self.pending is not None)
            return
        try:
            self.journal.record_observation(self.key,value)
        except WalletOperationError as exc:
            status_message(self.current,str(exc)+" · no automatic retry.","unavailable")
            self.check.setEnabled(self.pending is not None)
            return
        self._reload()
        status_message(self.current,value.state.replace("_"," "),
                       "ready" if value.state=="CONFIRMED" else
                       "unavailable" if value.state in ("FAILED_ON_LEDGER","UNAVAILABLE","UNCONFIRMED") else "idle")
        self.details.setText(value.detail)
        if value.terminal:
            self.running=False
            self.timer.stop()
            self.toggle.setText("Start monitoring")
            self.toggle.setEnabled(False)
            if value.state=="CONFIRMED":
                self.bot.refresh_public_records()

    def reject(self):
        self.closed=True
        self.running=False
        self.timer.stop()
        super().reject()

    def closeEvent(self,event):
        self.closed=True
        self.running=False
        self.timer.stop()
        super().closeEvent(event)
