"""StellarBot RC desktop workspace: public account observation only."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot, Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QFrame, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from stellarbot_app.brand import DESKTOP_STYLE, brand_icon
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
        self.setWindowTitle("StellarBot | Account monitor")
        self.setWindowIcon(brand_icon())
        self.setStyleSheet(DESKTOP_STYLE)
        self.resize(1050, 820)
        self.setMinimumSize(420, 400)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        main = QWidget(objectName="canvas")
        layout = QVBoxLayout(main)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(56, 56))
        logo.setAccessibleName("StellarBot logo")
        header.addWidget(logo, alignment=Qt.AlignmentFlag.AlignTop)
        heading = QVBoxLayout()
        heading.addWidget(QLabel("StellarBot", objectName="title"))
        heading.addWidget(QLabel("STELLAR ACCOUNT INTELLIGENCE", objectName="eyebrow"))
        note = QLabel("Release candidate · Public observation only", objectName="muted")
        note.setWordWrap(True)
        heading.addWidget(note)
        header.addLayout(heading, 1)
        layout.addLayout(header)
        self._research_workspace = None
        self.research_button = QPushButton("Open Paper Research")
        self.research_button.setAccessibleName("Open offline paper research")
        self.research_button.clicked.connect(self.open_research)
        layout.addWidget(self.research_button)

        scope, scope_layout = self._card("Account scope", "Select a network and enter a public address.")
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.network = QComboBox()
        self.network.addItems(["testnet", "mainnet"])
        self.network.setAccessibleName("Stellar network")
        self.account = QLineEdit()
        self.account.setPlaceholderText("Stellar public address (G...)")
        self.account.setMaxLength(56)
        self.account.setAccessibleName("Stellar public account address")
        network_label = QLabel("&Network")
        network_label.setBuddy(self.network)
        address_label = QLabel("&Public account")
        address_label.setBuddy(self.account)
        form.addRow(network_label, self.network)
        form.addRow(address_label, self.account)
        scope_layout.addLayout(form)
        self.refresh = QPushButton("&Check account balances")
        self.refresh.setAccessibleName("Check account balances")
        scope_layout.addWidget(self.refresh)
        self.status = QLabel("Enter a public account address to start.", objectName="status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        scope_layout.addWidget(self.status)
        layout.addWidget(scope)

        overview, overview_layout = self._card("Observed account", "Values come from the selected Horizon network.")
        self.native_metric = QLabel("—", objectName="metric")
        self.native_metric.setWordWrap(True)
        self.native_metric.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.native_metric.setAccessibleName("Observed native XLM balance")
        self.rows_metric = QLabel("No observation yet", objectName="muted")
        self.rows_metric.setWordWrap(True)
        overview_layout.addWidget(QLabel("NATIVE XLM · OBSERVED", objectName="eyebrow"))
        overview_layout.addWidget(self.native_metric)
        overview_layout.addWidget(self.rows_metric)
        layout.addWidget(overview)

        holdings, holdings_layout = self._card("Asset balances", "Exact issuers and pool IDs distinguish assets with the same code.")
        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Observed asset balances")
        self.table.setHorizontalHeaderLabels(["Asset", "Issuer / pool", "Observed balance", "Trustline"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for col, width in enumerate((105, 355, 170, 155)):
            self.table.setColumnWidth(col, width)
        self.table.setMinimumHeight(225)
        holdings_layout.addWidget(self.table)
        layout.addWidget(holdings, 1)
        warning, warning_layout = self._card("Read-only safety boundary",
            "Observed balances are not spendable-balance or settlement evidence. "
            "Trading, transfers and trustline changes are disabled. Never enter a wallet secret.")
        layout.addWidget(warning)
        scroll.setWidget(main)
        self.setCentralWidget(scroll)
        self.refresh.clicked.connect(self._request)
        self.account.returnPressed.connect(self._request)
        self.account.textChanged.connect(self._invalidate)
        self.network.currentTextChanged.connect(self._invalidate)
        QWidget.setTabOrder(self.network, self.account)
        QWidget.setTabOrder(self.account, self.refresh)
        QWidget.setTabOrder(self.refresh, self.table)

    @Slot()
    def open_research(self):
        from stellarbot_app.research_workspace import ResearchWorkspace

        if self._research_workspace is None:
            self._research_workspace = ResearchWorkspace(self)
        self._research_workspace.show()
        self._research_workspace.raise_()
        self._research_workspace.activateWindow()

    @staticmethod
    def _card(title, subtitle):
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)
        layout.addWidget(QLabel(title, objectName="sectionTitle"))
        description = QLabel(subtitle, objectName="muted")
        description.setWordWrap(True)
        layout.addWidget(description)
        return card, layout

    def _set_status(self, message, error=False):
        self.status.setProperty("state", "error" if error else "normal")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(message)

    def _invalidate(self):
        self._generation += 1
        self.table.setRowCount(0)
        self.native_metric.setText("—")
        self.rows_metric.setText("No observation yet")
        self._set_status("Account or network changed. Refresh to get new evidence.")

    @Slot()
    def _request(self):
        if self._busy:
            return
        account, network = self.account.text().strip(), self.network.currentText()
        self._invalidate()
        if not valid_account(account):
            self._set_status("Enter a valid Stellar public account address.", error=True)
            return
        self._busy = True
        self.refresh.setEnabled(False)
        self._set_status("Checking Horizon…")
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
            self._set_status(error, error=True)
            return
        if (snapshot is None or snapshot.account_id != self.account.text().strip()
                or snapshot.network != self.network.currentText()):
            self._set_status("Account observation did not match the current selection.", error=True)
            return
        self.table.setRowCount(len(snapshot.balances))
        for index, balance in enumerate(snapshot.balances):
            trust = ("Authorized" if balance.authorized is True else
                     "Not authorized" if balance.authorized is False else "Not applicable / unknown")
            for col, value in enumerate((balance.code, balance.issuer, format(balance.amount, "f"), trust)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(index, col, item)
        native = next((b for b in snapshot.balances if b.kind == "native"), None)
        self.native_metric.setText(format(native.amount, "f") if native else "Unavailable")
        self.rows_metric.setText(f"{len(snapshot.balances)} observed asset balance records")
        self._set_status(f"{snapshot.network} · last account change ledger {snapshot.ledger} · "
                            f"observed {snapshot.observed_at.isoformat()}")

    def closeEvent(self, event):
        if self._research_workspace is not None and not self._research_workspace.close():
            event.ignore()
            return
        self._generation += 1
        self._pool.clear()
        # The bounded request may still finish; wait before destroying the receiver.
        self._pool.waitForDone()
        super().closeEvent(event)
