"""Original transaction workspace; public receiving and exact-asset review."""
from decimal import Decimal, InvalidOperation
from PySide6.QtWidgets import QApplication, QFrame, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QComboBox, QPushButton
from stellarbot_app.public_account import valid_account
from src.modules.frames.workspace_ui import RecordPanel, asset_identity, secondary, label, status_message


class Transactions(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller,title="Transactions",
            subtitle="Prepare a payment review and inspect recent ledger transactions. A review never sends money.",
            resource="transactions", columns=[
                ("Hash",lambda r:r.get("hash")), ("Created at (UTC)",lambda r:r.get("created_at")),
                ("Source",lambda r:r.get("source_account")), ("Ledger",lambda r:r.get("ledger")),
                ("Operations",lambda r:r.get("operation_count")),
                ("Fee (stroops)",lambda r:r.get("fee_charged")),
                ("Successful",lambda r:r.get("successful")),
            ])
        panel = QFrame(objectName="card")
        form = QFormLayout(panel)
        form.setContentsMargins(16,12,16,12)
        self.source_entry = QLineEdit(controller.account_id)
        self.source_entry.setReadOnly(True)
        self.destination_entry = QLineEdit()
        self.destination_entry.setPlaceholderText("Recipient public Stellar address")
        self.asset_choice = QComboBox()
        self.amount_entry = QLineEdit()
        self.amount_entry.setPlaceholderText("e.g. 5.25")
        form.addRow("Source account",self.source_entry)
        form.addRow("Destination",self.destination_entry)
        form.addRow("Exact asset", self.asset_choice)
        form.addRow("Amount",self.amount_entry)
        actions = QHBoxLayout()
        self.deposit_button = secondary("Copy receive address",self.deposit_asset)
        self.withdraw_button = QPushButton("Review payment")
        self.withdraw_button.clicked.connect(self.withdraw_asset)
        self.submit_button = secondary("Submit transaction", self.submit_transaction)
        self.submit_button.setEnabled(False)
        self.submit_button.setToolTip("Requires verified wallet signing and settlement integration.")
        for button in (self.deposit_button,self.withdraw_button,self.submit_button):
            actions.addWidget(button)
        form.addRow(actions)
        self.review_status=label("Enter a destination and amount. No signing authority is currently available.","workspaceStatus")
        form.addRow(self.review_status)
        self.layout_body.insertWidget(1,panel)
        self.execution_button=secondary("Execution monitor",self.open_execution_monitor)
        self.layout_body.insertWidget(2,self.execution_button)
        self.history_listbox = self.table  # original history surface now sortable
        self._asset_version=None
        self.load_assets()

    def open_execution_monitor(self):
        from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog
        dialog=ExecutionMonitorDialog(self,self.controller)
        dialog.exec()
        dialog.deleteLater()

    def populate_table(self):
        super().populate_table()
        if hasattr(self,"asset_choice"):
            self.load_assets()

    def load_assets(self):
        observation=self.bot.records.get("balances")
        if getattr(self,"_asset_version",None) == observation:
            return
        self._asset_version=observation
        selected=self.asset_choice.currentData()
        self.asset_choice.clear()
        for row in observation.rows:
            if row.get("asset_type") == "native" or (row.get("asset_type","").startswith("credit_") and row.get("is_authorized") is True):
                self.asset_choice.addItem(asset_identity(row),row)
        if selected:
            for i in range(self.asset_choice.count()):
                if asset_identity(self.asset_choice.itemData(i))==asset_identity(selected):
                    self.asset_choice.setCurrentIndex(i)
                    break

    def deposit_asset(self):
        QApplication.clipboard().setText(self.controller.account_id)
        status_message(self.review_status,f"Public {self.controller.network} receiving address copied. Verify the asset, exact issuer and network before sending.","ready")

    def withdraw_asset(self):
        target=self.destination_entry.text().strip()
        asset=self.asset_choice.currentData()
        obs=self.bot.records.get("balances")
        try:
            amount=Decimal(self.amount_entry.text().strip())
            if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -7:
                raise ValueError
        except (InvalidOperation, ValueError):
            status_message(self.review_status,"Enter a positive amount with at most seven decimal places.","unavailable")
            return
        if not valid_account(target) or target==self.controller.account_id:
            status_message(self.review_status,"Enter a valid, different Stellar recipient address.","unavailable")
            return
        current_asset = next((r for r in obs.rows if asset and asset_identity(r)==asset_identity(asset)),None)
        if not current_asset or obs.state!="ready" or not obs.observed_at:
            status_message(self.review_status,"Fresh account and issuer evidence required.","unavailable")
            return
        from datetime import datetime,timezone
        if (datetime.now(timezone.utc)-obs.observed_at).total_seconds()>120:
            status_message(self.review_status,"Balance evidence is stale. Refresh before review.","unavailable")
            return
        if amount>Decimal(current_asset["balance"]):
            status_message(self.review_status,"Amount exceeds observed balance.","unavailable")
            return
        status_message(self.review_status,f"Review only · {amount} {asset_identity(asset)} → {target} · {self.controller.network}. Spendability, reserves, destination trustline and fees not validated; no transaction prepared or sent.","ready")

    def submit_transaction(self):
        status_message(self.review_status,"Submission requires explicit wallet authorization and verified reconciliation.","unavailable")

    def fetch_transaction_history(self):
        self.populate_table()

