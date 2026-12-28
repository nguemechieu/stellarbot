"""Account's existing Stellar offers with explicit wallet-authorized management."""
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout
from PySide6.QtCore import QTimer
from src.modules.frames.workspace_ui import RecordPanel, asset_identity, secondary, status_message, label
from src.modules.frames.manual_trade_runner import ManualTradeRunner
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from stellarbot_app.dex_orders import parse_offer, order_price
from stellarbot_app.wallet_operations import WalletOperationError, amount


def symbol(row, key):
    return asset_identity(row.get(key)).split(":",1)[0]


class OfferAmendDialog(QDialog):
    """Edit only user-selected offer terms; no signing or receipt screen."""

    def __init__(self,parent,offer):
        super().__init__(parent)
        self.setWindowTitle("Amend existing order")
        self.setObjectName("offerAmend")
        self.setStyleSheet("QDialog#offerAmend { background:#0D1725; }")
        self.setMinimumWidth(430)
        layout=QVBoxLayout(self)
        layout.addWidget(label(f"Offer #{offer.offer_id}", "workspaceHeading"))
        layout.addWidget(label(f"Selling: {offer.selling}\nBuying: {offer.buying}"))
        form=QFormLayout()
        self.quantity=QLineEdit(format(offer.amount,"f"))
        self.price=QLineEdit(f"{offer.n}/{offer.d}")
        form.addRow("Remaining selling amount",self.quantity)
        form.addRow("Buying units per selling unit",self.price)
        layout.addLayout(form)
        self.error=label("", "workspaceStatus")
        self.error.hide()
        layout.addWidget(self.error)
        buttons=QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(secondary("Cancel",self.reject))
        apply=QPushButton("Apply amendment")
        apply.clicked.connect(self._apply)
        buttons.addWidget(apply)
        layout.addLayout(buttons)
        self.terms=None

    def _apply(self):
        try:
            qty=amount(self.quantity.text().strip())
            price=self.price.text().strip()
            order_price(price)
            self.terms=(format(qty,"f"),price)
        except WalletOperationError as exc:
            status_message(self.error,str(exc),"unavailable")
            self.error.show()
            return
        self.accept()


class Offers(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Active offers",
            subtitle="Open offers belonging to the connected account · price is buying units per selling unit.",
            resource="offers", columns=[
                ("Offer ID",lambda r:r.get("id")),
                ("Selling",lambda r:symbol(r,"selling"),lambda r:asset_identity(r.get("selling"))),
                ("Buying",lambda r:symbol(r,"buying"),lambda r:asset_identity(r.get("buying"))),
                ("Price",lambda r:r.get("price")),
                ("Remaining selling",lambda r:r.get("amount")),
                ("Seller",lambda r:r.get("seller")),
                ("Modified ledger",lambda r:r.get("last_modified_ledger")),
            ])
        self.placeholder = self.status_label
        self.runner=ManualTradeRunner(self,controller,self.bot)
        self.runner.finished.connect(self._trade_finished)
        row=QHBoxLayout()
        self.amend_button=secondary("Amend selected…",lambda:self._manage("amend"))
        self.cancel_button=secondary("Cancel selected",lambda:self._manage("cancel"))
        self.check_button=secondary("Check outstanding transaction",self._check_trade)
        for button in (self.amend_button,self.cancel_button,self.check_button,secondary("Execution monitor",self._open_monitor)):
            row.addWidget(button)
        row.addStretch()
        self.layout_body.insertLayout(2,row)
        self.trade_error=label("", "workspaceStatus")
        self.trade_error.hide()
        self.layout_body.insertWidget(3,self.trade_error)
        self.trade_timer=QTimer(self)
        self.trade_timer.timeout.connect(lambda:self._refresh_controls() if self.isVisible() else None)
        self.trade_timer.start(1000)
        self._refresh_controls()

    def _open_monitor(self):
        from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog
        dialog=ExecutionMonitorDialog(self,self.controller)
        dialog.exec()
        dialog.deleteLater()

    def _refresh_controls(self):
        online=self.runner.online()
        pending=False
        if online:
            try:
                pending=self.runner.scope in PendingOperationJournal()
            except WalletOperationError as exc:
                status_message(self.trade_error,str(exc),"unavailable")
                self.trade_error.show()
                pending=True
        free=online and not self.runner.busy and not pending
        self.amend_button.setEnabled(free)
        self.cancel_button.setEnabled(free)
        self.amend_button.setText("Processing…" if self.runner.busy else "Amend selected…")
        self.check_button.setVisible(online and pending and not self.runner.busy)

    def _show_error(self,message):
        status_message(self.trade_error,message,"unavailable")
        self.trade_error.show()

    def _manage(self,kind):
        self._refresh_controls()
        if not self.runner.online() or self.runner.busy or not self.amend_button.isEnabled():
            return
        signer=getattr(self.controller,"signing_session",None)
        if signer is None or not signer.permits_manual_order(*self.runner.scope):
            self._show_error("Enable trading in the workspace before changing an offer.")
            return
        try:
            offer=parse_offer(self.selected_record(),self.controller.account_id)
        except WalletOperationError as exc:
            self._show_error(str(exc))
            return
        if kind=="amend":
            dialog=OfferAmendDialog(self,offer)
            accepted=dialog.exec()==QDialog.DialogCode.Accepted
            terms=dialog.terms
            dialog.deleteLater()
            if not accepted or terms is None:
                return
            order=(kind,offer,*terms)
        elif kind=="cancel":
            order=(kind,offer)
        else:
            return
        self.trade_error.hide()
        self.trade_error.clear()
        self.runner.start(offer_change=order)
        self._refresh_controls()

    def _check_trade(self):
        self.trade_error.hide()
        self.trade_error.clear()
        self.runner.check()
        self._refresh_controls()

    def _trade_finished(self,result):
        if result.error:
            self._show_error(result.error)
        else:
            self.trade_error.clear()
            self.trade_error.hide()
        self._refresh_controls()

    def _show_offer_details(self,*_args):
        self.show_details()

