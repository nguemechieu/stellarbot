"""Bounded public classic pool catalog with exact-asset selection."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from src.modules.frames.workspace_ui import LatestQuery
from stellarbot_app.wallet_operations import asset_text, discover_pools, WalletOperationError
from stellarbot_app.market_labels import pair_key, pair_labels


class PoolDiscovery(QDialog):
    def __init__(self,parent,controller,*,reader=discover_pools):
        super().__init__(parent)
        self.controller=controller
        self.network=controller.network
        self.bot=controller.bot
        self.reader=reader
        self.rows=()
        self.setWindowTitle("Discover Stellar liquidity pools")
        self.resize(950,580)
        layout=QVBoxLayout(self)
        title=QLabel(f"{self.network.upper()} · public pool catalog")
        layout.addWidget(title)
        form=QFormLayout()
        self.first=QLineEdit()
        self.second=QLineEdit()
        self.first.setPlaceholderText("Optional: XLM or CODE:PUBLIC_ISSUER")
        self.second.setPlaceholderText("Optional: XLM or CODE:PUBLIC_ISSUER")
        form.addRow("Reserve asset 1",self.first)
        form.addRow("Reserve asset 2",self.second)
        layout.addLayout(form)
        controls=QHBoxLayout()
        self.search=QPushButton("Search pools")
        self.search.clicked.connect(self._search)
        self.deposit=QPushButton("Add liquidity to selected…")
        self.deposit.setEnabled(False)
        self.deposit.clicked.connect(self._deposit)
        controls.addWidget(self.search)
        controls.addWidget(self.deposit)
        layout.addLayout(controls)
        self.status=QLabel("Search up to 50 public pools. Reserves are observations, not executable quotes.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table=QTableWidget(0,6)
        self.table.setHorizontalHeaderLabels(["Market","Reserve A","Reserve B","Total shares","Trustlines","Pool ID"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection)
        layout.addWidget(self.table,1)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        if getattr(controller,"offline",False):
            self.search.setEnabled(False)
            self.status.setText("Offline mode · pool discovery unavailable.")

    def _current(self):
        return self.controller.bot is self.bot and self.controller.network==self.network and not getattr(self.controller,"offline",False)

    def _search(self):
        if not self._current():
            return
        self.rows=()
        self.table.setRowCount(0)
        self.deposit.setEnabled(False)
        self.search.setEnabled(False)
        self.status.setText("Reading exact pool observations…")
        network,a,b=self.network,self.first.text().strip(),self.second.text().strip()
        def read():
            try:
                return self.reader(network,a,b),""
            except WalletOperationError as exc:
                return (),str(exc)
        self.query.submit(read)

    def _complete(self,value,error):
        self.search.setEnabled(self._current())
        if not self._current():
            return
        if error or value is None:
            self.status.setText("Pool catalog unavailable.")
            return
        self.rows,message=value
        if message:
            self.status.setText(message)
            return
        self.table.setRowCount(len(self.rows))
        labels=pair_labels([(pool.first,pool.second) for pool in self.rows])
        for index,pool in enumerate(self.rows):
            pair=labels[pair_key((pool.first,pool.second))]
            exact=f"{asset_text(pool.first)} / {asset_text(pool.second)}"
            values=(pair,str(pool.reserve_a),str(pool.reserve_b),str(pool.total_shares),str(pool.trustlines),pool.pool_id[:10]+"…")
            for column,text in enumerate(values):
                item=QTableWidgetItem(text)
                item.setToolTip(exact if column==0 else pool.pool_id if column==5 else text)
                if column==0:
                    item.setData(Qt.ItemDataRole.UserRole,pool.pool_id)
                self.table.setItem(index,column,item)
        self.status.setText(f"{len(self.rows)} matching pools · first 50 maximum · exact identities in tooltips.")

    def _selection(self):
        self.deposit.setEnabled(self._current() and bool(self.table.selectedItems()) and 0<=self.table.currentRow()<len(self.rows))

    def _deposit(self):
        row=self.table.currentRow()
        if not self._current() or not 0<=row<len(self.rows):
            return
        pool=self.rows[row]
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"pool",first=asset_text(pool.first),second=asset_text(pool.second))
        dialog.exec()
        dialog.deleteLater()
