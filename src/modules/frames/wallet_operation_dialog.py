"""Explicit external-wallet workflow for trustlines and liquidity deposits."""
from datetime import datetime, timezone
from os import environ
import json
import re

from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import (
    QApplication, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from src.modules.frames.workspace_ui import LatestQuery
from stellarbot_app.dex_orders import prepare_limit, prepare_amend, prepare_cancel
from stellarbot_app.wallet_operations import (
    WalletOperationError, prepare_pool, prepare_trustline, prepare_withdraw,
    prepare_remove_trustline, prepare_remove_pool_trustline, reconcile, submit_signed, validate_signed,
)


class PendingOperationJournal:
    """Persist only public network/account, transaction hash and expiry."""

    def __init__(self, settings=None):
        self.settings=settings if settings is not None else QSettings("StellarBot","WalletOperations")

    def _name(self,key):
        return "pending/"+"/".join(key)

    def _sync(self):
        self.settings.sync()
        if self.settings.status()!=QSettings.Status.NoError:
            raise WalletOperationError("Pending-operation journal unavailable. No submission allowed.")

    def __contains__(self,key):
        self._sync()
        return self.settings.contains(self._name(key))

    def __getitem__(self,key):
        self._sync()
        try:
            tx_hash,expires=json.loads(self.settings.value(self._name(key),""))
            if not isinstance(tx_hash,str) or not re.fullmatch(r"[0-9a-f]{64}",tx_hash) or type(expires) is not int or expires<=0:
                raise ValueError
            return tx_hash,expires
        except (ValueError,TypeError):
            raise WalletOperationError("Pending journal entry invalid; reconcile independently before further operations.") from None

    def __setitem__(self,key,value):
        self._sync()
        if self.settings.contains(self._name(key)) and self[key]!=value:
            raise WalletOperationError("Another operation is pending for this account.")
        self.settings.setValue(self._name(key),json.dumps(value))
        self._sync()

    def pop(self,key,default=None):
        self._sync()
        self.settings.remove(self._name(key))
        self._sync()


class WalletOperationDialog(QDialog):
    def __init__(self, parent, controller, kind, *, code="", issuer="", pool_id="", first="XLM", second="", selected_offer=None, quantity="", limit_price=""):
        super().__init__(parent)
        self.controller, self.kind = controller, kind
        self.selected_offer=selected_offer
        self.network, self.account = controller.network, controller.account_id
        self.bot = controller.bot
        self.key = (self.network,self.account)
        self.registry=PendingOperationJournal()
        self.prepared=None
        self.busy=False
        self.action=None
        self.attempted=False
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self.setWindowTitle({"trust":"Add trustline","pool":"Create / add liquidity",
                             "withdraw":"Withdraw liquidity","remove":"Remove unused trustline",
                             "remove_pool":"Remove empty pool-share trustline",
                             "buy":"Limit buy", "sell":"Limit sell", "amend":"Amend offer", "cancel":"Cancel offer"}[kind])
        self.resize(820,720)
        layout=QVBoxLayout(self)
        heading=QLabel(f"{self.network.upper()} · {self.account}")
        heading.setWordWrap(True)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(heading)
        notice=QLabel("Prepare, inspect, and sign using your own trusted Stellar wallet. Never paste a secret seed here. Actions may commit balances, create reserves, or modify outstanding offers.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.fields={}
        form=QFormLayout()
        if kind in ("amend","cancel") and selected_offer is None:
            raise WalletOperationError("Select an exact current offer first.")
        if kind in ("amend","cancel"):
            offer=selected_offer
            exact=QLabel(f"Offer #{offer.offer_id} · {offer.selling} → {offer.buying}\nObserved remaining: {offer.amount} · price {offer.n}/{offer.d}")
            exact.setTextFormat(Qt.TextFormat.PlainText)
            exact.setWordWrap(True)
            layout.addWidget(exact)
        entries={
            "trust": (("code","Asset code",code),("issuer","Exact public issuer",issuer),("limit","Trustline limit","1000")),
            "pool": (("first","Asset 1 (XLM or CODE:ISSUER)",first),("second","Asset 2 (CODE:ISSUER)",second),
                     ("first_max","Maximum amount of asset 1",""),("second_max","Maximum amount of asset 2",""),
                     ("minimum","Minimum price (asset 1 / asset 2)",""),("maximum","Maximum price (asset 1 / asset 2)","")),
            "withdraw": (("pool_id","Exact pool ID",pool_id),("shares","Shares to withdraw",""),
                         ("minimum_a",f"Minimum A ({first.split(':')[0] or 'A'}) to receive",""),
                         ("minimum_b",f"Minimum B ({second.split(':')[0] or 'B'}) to receive","")),
            "remove": (("code","Asset code",code),("issuer","Exact public issuer",issuer)),
            "remove_pool": (("pool_id","Exact pool ID",pool_id),),
            "buy": (("first","Base asset (exact)",first),("second","Quote asset (exact)",second),("quantity","Base quantity",quantity),("price","Maximum quote per base",limit_price)),
            "sell": (("first","Base asset (exact)",first),("second","Quote asset (exact)",second),("quantity","Base quantity",quantity),("price","Minimum quote per base",limit_price)),
            "amend": (("quantity","New remaining selling quantity",""),("price","Buying units per selling unit","")),
            "cancel": (),
        }[kind]
        for key,name,value in entries:
            self.fields[key]=QLineEdit(value)
            if key in ("minimum_a","minimum_b"):
                self.fields[key].setToolTip(first if key=="minimum_a" else second)
            if kind in ("buy","sell") and key in ("first","second"):
                self.fields[key].setReadOnly(True)
            form.addRow(name,self.fields[key])
        layout.addLayout(form)
        self.prepare=QPushButton("Prepare unsigned transaction")
        self.prepare.clicked.connect(self._prepare)
        layout.addWidget(self.prepare)
        self.summary=QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setPlaceholderText("The exact operations, reserve, fees, expiry and transaction hash appear here.")
        layout.addWidget(self.summary,2)
        self.copy=QPushButton("Copy unsigned XDR for wallet")
        self.copy.setEnabled(False)
        self.copy.clicked.connect(self._copy)
        layout.addWidget(self.copy)
        self.signed=QPlainTextEdit()
        self.signed.setPlaceholderText("Optional: paste externally signed transaction XDR (not a secret key).")
        self.signed.setMaximumHeight(90)
        self.signed.setEnabled(False)
        layout.addWidget(self.signed)
        actions=QHBoxLayout()
        self.submit=QPushButton("Submit signed transaction")
        self.submit.setEnabled(False)
        self.submit.clicked.connect(self._submit)
        self.check=QPushButton("Check ledger confirmation")
        self.check.setEnabled(False)
        self.check.clicked.connect(self._check)
        self.close_button=QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        for button in (self.submit,self.check,self.close_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.status=QLabel("No transaction prepared.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        try:
            if self.key in self.registry:
                tx_hash,expires=self.registry[self.key]
                self.summary.setPlainText(f"Outstanding transaction: {tx_hash}\nExpires: {datetime.fromtimestamp(expires,timezone.utc):%Y-%m-%d %H:%M:%S} UTC")
                self.status.setText("Reconcile the outstanding transaction before preparing another.")
                self._lock_inputs()
                self.check.setEnabled(True)
        except WalletOperationError as exc:
            self._lock_inputs()
            self.status.setText(str(exc))
        if getattr(controller,"offline",False):
            self._lock_inputs()
            self.check.setEnabled(False)
            self.status.setText("Offline mode · wallet operations unavailable.")

    def _current(self):
        return (not getattr(self.controller,"offline",False)
                and self.controller.bot is self.bot
                and (self.controller.network,self.controller.account_id)==self.key)

    def _lock_inputs(self):
        self.prepare.setEnabled(False)
        for field in self.fields.values():
            field.setEnabled(False)

    def _busy(self, value):
        self.busy=value
        self.close_button.setEnabled(not value)
        try:
            pending=self.key in self.registry
        except WalletOperationError:
            pending=False
        self.check.setEnabled(not value and (self.prepared is not None or pending))
        self.copy.setEnabled(not value and self.prepared is not None and not self.attempted)
        allow=self.network!="mainnet" or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1"
        self.submit.setEnabled(not value and self.prepared is not None and not self.attempted and allow)
        self.signed.setEnabled(self.submit.isEnabled())

    def _prepare(self):
        if not self._current() or self.busy:
            return
        try:
            if self.key in self.registry:
                self.status.setText("Reconcile the outstanding transaction before preparing another.")
                return
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        values={k:v.text().strip() for k,v in self.fields.items()}
        fn, keys={
            "trust": (prepare_trustline,("code","issuer","limit")),
            "pool": (prepare_pool,("first","second","first_max","second_max","minimum","maximum")),
            "withdraw": (prepare_withdraw,("pool_id","shares","minimum_a","minimum_b")),
            "remove": (prepare_remove_trustline,("code","issuer")),
            "remove_pool": (prepare_remove_pool_trustline,("pool_id",)),
            "buy": (prepare_limit,("first","second","quantity","price")),
            "sell": (prepare_limit,("first","second","quantity","price")),
            "amend": (prepare_amend,("quantity","price")),
            "cancel": (prepare_cancel,()),
        }[self.kind]
        args=tuple(values[key] for key in keys)
        if self.kind in ("buy","sell"):
            args=(self.kind,*args)
        elif self.kind in ("amend","cancel"):
            args=(self.selected_offer,*args)
        network,account=self.network,self.account
        self.action="prepare"
        self._lock_inputs()
        self._busy(True)
        self.status.setText("Reading current account, ledger fees and reserves…")
        self.query.submit(lambda: self._safe(lambda:fn(network,account,*args)))

    @staticmethod
    def _safe(fn):
        try:
            return fn(), ""
        except WalletOperationError as exc:
            return None,str(exc)
        except Exception:
            return None,"Wallet operation unavailable."

    def _copy(self):
        if self.prepared is not None and self._current():
            try:
                self.registry[self.key]=(self.prepared.tx_hash,self.prepared.expires)
            except WalletOperationError as exc:
                self.status.setText(str(exc))
                return
            QApplication.clipboard().setText(self.prepared.xdr)
            self.status.setText("Unsigned XDR copied. Inspect and sign in your wallet, then submit there or paste the signed XDR here. Check ledger status before another attempt.")

    def _submit(self):
        if not self._current() or self.prepared is None or self.busy or self.attempted:
            return
        raw=self.signed.toPlainText().strip()
        self.signed.clear()
        try:
            signed=validate_signed(self.prepared,raw)
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        if QMessageBox.question(self,"Confirm network submission",
            f"Submit the signed transaction on {self.network.upper()}?\n{self.prepared.tx_hash}\nThis may change reserves, balances and open offers.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            self.status.setText("Cancelled. No submission made.")
            return
        try:
            self.registry[self.key]=(self.prepared.tx_hash,self.prepared.expires)
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        self.attempted=True
        prepared=self.prepared
        self.action="submit"
        self._busy(True)
        self.status.setText("Submitting exact signed envelope and checking ledger. Do not retry.")
        self.query.submit(lambda:self._safe(lambda:submit_signed(prepared,signed)))

    def _check(self):
        if not self._current() or self.busy:
            return
        try:
            if self.key in self.registry:
                tx_hash,expires=self.registry[self.key]
            elif self.prepared is not None:
                tx_hash,expires=self.prepared.tx_hash,self.prepared.expires
                self.registry[self.key]=(tx_hash,expires)
            else:
                return
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        self.action="check"
        network=self.network
        self._busy(True)
        self.query.submit(lambda:self._safe(lambda:reconcile(network,tx_hash,expires=expires)))

    def _complete(self,result,error):
        action=self.action
        self.action=None
        self._busy(False)
        if not self._current():
            self.status.setText("Session changed. Reconcile the transaction using its hash before retrying.")
            return
        value,message=(None,"Provider unavailable.") if error or result is None else result
        if action=="prepare":
            if value is None:
                self.status.setText(message)
                self.prepare.setEnabled(True)
                for field in self.fields.values():
                    field.setEnabled(True)
                return
            self.prepared=value
            self.summary.setPlainText(value.summary+f"\n\nTransaction hash: {value.tx_hash}\nExpires: {datetime.fromtimestamp(value.expires,timezone.utc):%Y-%m-%d %H:%M:%S} UTC")
            self._busy(False)
            self.status.setText("Prepared unsigned XDR. Review and sign externally." if self.submit.isEnabled()
                else "Prepared unsigned XDR. Mainnet app submission requires opt-in; sign and submit with your trusted wallet.")
            return
        if value in ("CONFIRMED","FAILED_ON_LEDGER","EXPIRED_NOT_FOUND"):
            try:
                self.registry.pop(self.key,None)
            except WalletOperationError as exc:
                self.status.setText(value+" · "+str(exc))
                return
            self.attempted=True
            self.prepared=None
            self._busy(False)
            self.status.setText(value.replace("_"," ")+" · refresh account data or close.")
            if value=="CONFIRMED":
                self.controller.bot.refresh_public_records()
                if self.kind in ("buy","sell","amend","cancel"):
                    self.status.setText("CONFIRMED ON LEDGER · not a fill confirmation. Refresh Active Offers and Trade History.")
        else:
            self.status.setText((message or "UNCONFIRMED")+" · do not submit another transaction; check the hash again.")

    def reject(self):
        if not self.busy:
            self.signed.clear()
            super().reject()
