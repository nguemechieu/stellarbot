"""Read-only portfolio analytics for exact Stellar liquidity pools."""
from dataclasses import asdict
from decimal import Decimal
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QPushButton, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from src.modules.frames.workspace_ui import LatestQuery
from stellarbot_app.liquidity_analytics import fetch_portfolio
from stellarbot_app.market_data import write_new_bytes, MarketDataError
from stellarbot_app.wallet_operations import WalletOperationError


def _display(value):
    if value is None:
        return "Unavailable"
    if isinstance(value,Decimal):
        return format(value,".7f")
    return str(value)


def _symbol(asset):
    return asset.split(":",1)[0]


class LiquidityAnalyticsDialog(QDialog):
    def __init__(self,parent,controller,*,reader=fetch_portfolio):
        super().__init__(parent)
        self.controller=controller
        self.network,self.account,self.bot=controller.network,controller.account_id,controller.bot
        self.reader=reader
        self.report=None
        self.setWindowTitle("Liquidity portfolio analytics")
        self.resize(1150,700)
        layout=QVBoxLayout(self)
        heading=QLabel(f"{self.network.upper()} · {self.account}")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.status=QLabel("Read retained account effects and current pool observations.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions=QHBoxLayout()
        self.refresh=QPushButton("Refresh history")
        self.refresh.clicked.connect(self._refresh)
        self.export=QPushButton("Export evidence JSON")
        self.export.clicked.connect(self._export)
        self.export.setEnabled(False)
        actions.addWidget(self.refresh)
        actions.addWidget(self.export)
        actions.addStretch()
        layout.addLayout(actions)
        note=QLabel("Amounts and modeled P&L are in each pool's own reserve-B units, not USD. Pool-implied rates are not market quotes. LP vs hold includes fees and rebalancing; distinct fee earnings and pure impermanent loss are not isolated.")
        note.setWordWrap(True)
        layout.addWidget(note)
        tabs=QTabWidget()
        self.positions=self._table(["Market","Shares","Evidence","Basis A","Basis B","Basis (B units)",
                                    "Est. value (B units)","Gross realized (B)","Gross unrealized (B)","LP vs hold (B)"])
        self.activity=self._table(["UTC","Effect","Market","Shares","Amount A","Amount B","Effect cursor"])
        tabs.addTab(self.positions,"Pool positions")
        tabs.addTab(self.activity,"Historical deposits / withdrawals")
        layout.addWidget(tabs,2)
        self.details=QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Select a position to see scope, exact identifiers and evidence status.")
        self.details.setMaximumHeight(180)
        layout.addWidget(self.details)
        self.positions.itemSelectionChanged.connect(self._detail)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        if getattr(controller,"offline",False):
            self.refresh.setEnabled(False)
            self.status.setText("Offline mode · portfolio history unavailable.")

    def _table(self,headers):
        table=QTableWidget(0,len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.setAlternatingRowColors(True)
        return table

    def _current(self):
        return (not getattr(self.controller,"offline",False) and self.controller.bot is self.bot
            and (self.controller.network,self.controller.account_id)==(self.network,self.account))

    def _refresh(self):
        if not self._current():
            return
        self.report=None
        self.positions.setRowCount(0)
        self.activity.setRowCount(0)
        self.details.clear()
        self.export.setEnabled(False)
        self.refresh.setEnabled(False)
        self.status.setText("Scanning retained account effects and reconciling shares…")
        network,account=self.network,self.account
        def read():
            try:
                return self.reader(network,account),""
            except WalletOperationError as exc:
                return None,str(exc)
        self.query.submit(read)

    def _complete(self,result,error):
        self.refresh.setEnabled(self._current())
        if not self._current():
            self.report=None
            self.positions.setRowCount(0)
            self.activity.setRowCount(0)
            self.details.clear()
            self.export.setEnabled(False)
            self.status.setText("Account changed; earlier evidence discarded.")
            return
        if error or result is None or result[0] is None:
            self.status.setText((result[1] if result else "") or "Portfolio observation unavailable.")
            return
        report=result[0]
        if (report.network,report.account)!=(self.network,self.account):
            self.status.setText("Portfolio identity mismatch.")
            return
        self.report=report
        labels={}
        groups={}
        for position in report.positions:
            label=f"{_symbol(position.asset_a)}/{_symbol(position.asset_b)}"
            groups.setdefault(label,[]).append(position.pool_id)
        for label,ids in groups.items():
            for index,pool_id in enumerate(sorted(ids),1):
                labels[pool_id]=label if len(ids)==1 else f"{label} · {index}"
        self.positions.setRowCount(len(report.positions))
        for index,position in enumerate(report.positions):
            exact=f"{position.asset_a} / {position.asset_b}\n{position.pool_id}"
            values=(labels[position.pool_id],position.shares,position.state,position.basis_a,position.basis_b,
                    position.basis_quote,position.value_quote,position.realized_quote,position.unrealized_quote,position.hold_difference_quote)
            for column,value in enumerate(values):
                item=QTableWidgetItem(_display(value))
                item.setToolTip(exact if column==0 else position.reason if column==2 else _display(value))
                if column==0:
                    item.setData(Qt.ItemDataRole.UserRole,position.pool_id)
                self.positions.setItem(index,column,item)
        self.activity.setRowCount(len(report.flows))
        for index,flow in enumerate(reversed(report.flows)):
            values=(flow.observed_at.strftime("%Y-%m-%d %H:%M:%S"),flow.kind,labels.get(flow.pool_id,
                    f"{_symbol(flow.asset_a)}/{_symbol(flow.asset_b)}"),flow.shares,flow.amount_a,flow.amount_b,flow.cursor)
            for column,value in enumerate(values):
                item=QTableWidgetItem(_display(value))
                item.setToolTip(f"{flow.asset_a} / {flow.asset_b}\n{flow.pool_id}" if column==2 else _display(value))
                self.activity.setItem(index,column,item)
        state="Account creation reached" if report.history_complete else "Partial history: "+report.history_reason
        self.status.setText(f"{state} · {report.scanned_effects} account effects scanned · Horizon ledger {report.latest_ledger} · {report.observed_at:%H:%M:%S} UTC")
        self.export.setEnabled(True)

    def _detail(self):
        if self.report is None:
            return
        row=self.positions.currentRow()
        if not 0<=row<len(self.report.positions):
            self.details.clear()
            return
        p=self.report.positions[row]
        self.details.setPlainText(
            f"Pool: {p.pool_id}\nA: {p.asset_a}\nB: {p.asset_b}\n"
            f"Observed deposits A/B: {_display(p.deposited_a)} / {_display(p.deposited_b)}\n"
            f"Observed withdrawals A/B: {_display(p.withdrawn_a)} / {_display(p.withdrawn_b)}\n"
            f"Estimated remaining reserves A/B: {_display(p.reserve_a)} / {_display(p.reserve_b)}\n"
            f"Evidence: {p.state} · {p.reason}")

    def _export(self):
        if self.report is None or not self._current():
            return
        path,_=QFileDialog.getSaveFileName(self,"Save portfolio evidence","liquidity-portfolio.json","JSON (*.json)")
        if not path:
            return
        try:
            payload=json.dumps(asdict(self.report),default=str,indent=2,sort_keys=True).encode("utf-8")
            write_new_bytes(path,payload)
            self.status.setText("Portfolio evidence exported without overwriting an existing file.")
        except MarketDataError as exc:
            self.status.setText(str(exc))
