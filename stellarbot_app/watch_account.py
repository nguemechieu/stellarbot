"""StellarBot RC desktop workspace: public account observation only."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot, Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from stellarbot_app.public_account import ObservationError, fetch_account, valid_account


class _Result(QObject):
    observed = Signal(int, object, str)


class _AccountRead(QRunnable):
    def __init__(self, generation, account_id, network, fetch):
        super().__init__()
        self.generation = generation
        self.account_id = account_id
        self.network = network
        self.fetch = fetch
        self.result = _Result()

    def run(self):
        try:
            snapshot = self.fetch(self.account_id, self.network)
            self.result.observed.emit(self.generation, snapshot, "")
        except ObservationError as error:
            self.result.observed.emit(self.generation, None, str(error))
        except Exception:
            self.result.observed.emit(self.generation, None, "Account observation failed.")


class WatchAccountWindow(QMainWindow):
    def __init__(self, fetch=fetch_account):
        super().__init__()
        self._fetch = fetch
        self._generation = 0
        self._busy = False
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self.setWindowTitle("StellarBot | Release candidate")
        self.resize(1050, 640)
        main = QWidget()
        layout = QVBoxLayout(main)
        title = QLabel("StellarBot")
        title.setStyleSheet("font-size: 30px; font-weight: 600;")
        layout.addWidget(title)
        layout.addWidget(QLabel("READ-ONLY RELEASE CANDIDATE · no wallet secret or signing"))
        form = QFormLayout()
        self.network = QComboBox()
        self.network.addItems(["testnet", "mainnet"])
        self.account = QLineEdit()
        self.account.setPlaceholderText("Stellar public address (G...)")
        self.account.setMaxLength(56)
        form.addRow("Network", self.network)
        form.addRow("Public account", self.account)
        layout.addLayout(form)
        self.refresh = QPushButton("Check account balances")
        layout.addWidget(self.refresh)
        self.status = QLabel("Enter a public account address to start.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Asset", "Issuer / pool", "Observed balance", "Trustline"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        text = QLabel("Observed balances are not spendable-balance or settlement evidence. "
                      "Trading, transfers and trustline changes are disabled in this candidate.")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.setCentralWidget(main)
        self.refresh.clicked.connect(self._request)
        self.account.textChanged.connect(self._invalidate)
        self.network.currentTextChanged.connect(self._invalidate)

    def _invalidate(self):
        self._generation += 1
        self.table.setRowCount(0)
        self.status.setText("Account or network changed. Refresh to get new evidence.")

    @Slot()
    def _request(self):
        if self._busy:
            return
        account, network = self.account.text().strip(), self.network.currentText()
        self._invalidate()
        if not valid_account(account):
            self.status.setText("Enter a valid Stellar public account address.")
            return
        self._busy = True
        self.refresh.setEnabled(False)
        self.status.setText("Checking Horizon…")
        worker = _AccountRead(self._generation, account, network, self._fetch)
        worker.result.observed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self._pool.start(worker)

    @Slot(int, object, str)
    def _completed(self, generation, snapshot, error):
        self._busy = False
        self.refresh.setEnabled(True)
        if generation != self._generation:
            return
        if error:
            self.status.setText(error)
            return
        if (snapshot is None or snapshot.account_id != self.account.text().strip()
                or snapshot.network != self.network.currentText()):
            self.status.setText("Account observation did not match the current selection.")
            return
        self.table.setRowCount(len(snapshot.balances))
        for index, balance in enumerate(snapshot.balances):
            trust = ("Authorized" if balance.authorized is True else
                     "Not authorized" if balance.authorized is False else "Not applicable / unknown")
            for col, value in enumerate((balance.code, balance.issuer, format(balance.amount, "f"), trust)):
                self.table.setItem(index, col, QTableWidgetItem(value))
        self.status.setText(f"{snapshot.network} · last account change ledger {snapshot.ledger} · "
                            f"observed {snapshot.observed_at.isoformat()}")

    def closeEvent(self, event):
        self._generation += 1
        self._pool.clear()
        # The bounded request may still finish; wait before destroying the receiver.
        self._pool.waitForDone()
        super().closeEvent(event)
