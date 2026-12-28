"""Shared wallet execution and direct, locally authorized limit orders."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from os import environ
import json
import re

from PySide6.QtCore import Qt, QSettings, QLockFile, QTimer
from PySide6.QtWidgets import (
    QApplication, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from src.modules.frames.workspace_ui import LatestQuery
from stellarbot_app.execution_monitor import ExecutionEvidence, observe_execution, restore_evidence, validate_identity
from stellarbot_app.dex_orders import prepare_limit, prepare_amend, prepare_cancel
from stellarbot_app.dex_market import MarketIntent, prepare_market
from src.modules.engine.session_signing import verify_local_submission
from stellarbot_app.wallet_operations import (
    WalletOperationError, amount, prepare_pool, prepare_trustline, prepare_withdraw,
    prepare_remove_trustline, prepare_remove_pool_trustline, reconcile, submit_signed, validate_signed,
)


class PendingOperationJournal:
    """Persist only public network/account, transaction hash and expiry."""

    def __init__(self, settings=None):
        self.settings=settings if settings is not None else QSettings("StellarBot","WalletOperations")
        self._lock_depth=0

    def _lock_path(self):
        path=Path(self.settings.fileName())
        if path.is_absolute():
            return path.with_name(path.name+".execution.lock")
        root=Path.home()/".stellarbot"/"journal-locks"
        return root/(sha256(self.settings.fileName().encode()).hexdigest()+".lock")

    @contextmanager
    def _write_lock(self):
        """Serialize pending mutation across concurrent desktop processes."""
        if self._lock_depth:
            self._lock_depth+=1
            try:
                yield
            finally:
                self._lock_depth-=1
            return
        try:
            path=self._lock_path()
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            lock=QLockFile(str(path))
            if not lock.tryLock(0):
                raise WalletOperationError("Execution journal is busy; no submission or release allowed.")
        except OSError:
            raise WalletOperationError("Execution journal lock unavailable.") from None
        self._lock_depth=1
        try:
            yield
        finally:
            self._lock_depth=0
            lock.unlock()

    def _name(self,key):
        return "pending/"+"/".join(key)

    def _history_name(self,key,tx_hash):
        return "observed/"+"/".join(key)+"/"+tx_hash

    def _intent_name(self,key):
        return "intent/"+"/".join(key)

    def intent(self,key):
        self._sync()
        value=self.settings.value(self._intent_name(key),"UNKNOWN")
        return value if value in ("EXPORTED_UNSIGNED","SUBMISSION_REQUESTED","CHECK_ONLY") else "UNKNOWN"

    def intent_for(self,key,tx_hash):
        self._sync()
        if not re.fullmatch(r"[0-9a-f]{64}",tx_hash):
            raise WalletOperationError("Invalid execution hash.")
        raw=self.settings.value("intent_history/"+"/".join(key)+"/"+tx_hash,"")
        try:
            value=json.loads(raw)
            if value.get("intent") in ("EXPORTED_UNSIGNED","SUBMISSION_REQUESTED","CHECK_ONLY") and value.get("kind") in ("trust","pool","withdraw","remove","remove_pool","buy","sell","market_buy","market_sell","amend","cancel","bot_buy","bot_sell","unknown"):
                return value
        except (ValueError,TypeError,AttributeError):
            pass
        return {"intent":"UNKNOWN","kind":"unknown"}

    def mark_intent(self,key,intent,kind="unknown"):
        with self._write_lock():
            return self.mark_intent_locked(key,intent,kind)

    def mark_intent_locked(self,key,intent,kind="unknown"):
        if intent not in ("EXPORTED_UNSIGNED","SUBMISSION_REQUESTED","CHECK_ONLY"):
            raise WalletOperationError("Invalid public execution intent.")
        if key not in self:
            raise WalletOperationError("No pending transaction to track.")
        # Do not downgrade an explicit submission request to a later status check.
        if self.intent(key)=="SUBMISSION_REQUESTED" or (self.intent(key)=="EXPORTED_UNSIGNED" and intent=="CHECK_ONLY"):
            return
        digest,_=self[key]
        kind=kind if kind in ("trust","pool","withdraw","remove","remove_pool","buy","sell","market_buy","market_sell","amend","cancel","bot_buy","bot_sell") else "unknown"
        self.settings.setValue(self._intent_name(key),intent)
        self.settings.setValue("intent_history/"+"/".join(key)+"/"+digest,json.dumps({"intent":intent,"kind":kind}))
        self._sync()

    def evidence(self,key,tx_hash):
        self._sync()
        if not re.fullmatch(r"[0-9a-f]{64}",tx_hash):
            raise WalletOperationError("Invalid execution hash.")
        name=self._history_name(key,tx_hash)
        if not self.settings.contains(name):
            return None
        try:
            row=restore_evidence(json.loads(self.settings.value(name,"")),key)
            if row.tx_hash!=tx_hash:
                raise ValueError
            return row
        except (ValueError,TypeError,WalletOperationError):
            raise WalletOperationError("Execution history entry invalid; reconcile independently.") from None

    def history(self,key,limit=50):
        self._sync()
        prefix="observed/"+"/".join(key)+"/"
        records=[]
        for name in self.settings.allKeys():
            if name.startswith(prefix):
                digest=name[len(prefix):]
                records.append(self.evidence(key,digest))
        return sorted((r for r in records if r is not None),key=lambda r:r.observed_at,reverse=True)[:limit]

    def record_observation(self,key,value):
        with self._write_lock():
            return self.record_observation_locked(key,value)

    def record_observation_locked(self,key,value):
        """Persist public evidence before resolving the exact pending hash."""
        value=restore_evidence(value.public_record(),key)
        if key not in self or self[key]!=(value.tx_hash,value.expires):
            raise WalletOperationError("Pending transaction changed; no journal update.")
        previous=self.evidence(key,value.tx_hash)
        if previous is not None and previous.terminal:
            if (previous.state,previous.ledger,previous.ledger_time,previous.operation_count,previous.fee_stroops)!=(value.state,value.ledger,value.ledger_time,value.operation_count,value.fee_stroops):
                raise WalletOperationError("Terminal evidence conflict; reconcile independently.")
            value=previous
        self.settings.setValue(self._history_name(key,value.tx_hash),json.dumps(value.public_record(),sort_keys=True))
        self._sync()
        if value.terminal:
            # Repeat identity check before release. A provider error never clears.
            if key not in self or self[key]!=(value.tx_hash,value.expires):
                raise WalletOperationError("Pending transaction changed; no release.")
            self.pop(key)
        return value.state

    def bot_candle_seen(self,key,market_hash,candle):
        if not re.fullmatch(r"[0-9a-f]{64}",market_hash) or type(candle) is not int or candle<0:
            raise WalletOperationError("Invalid bot candle identity.")
        self._sync()
        value=self.settings.value("bot_candle/"+"/".join(key)+"/"+market_hash)
        if value is None:
            return False
        try:
            recorded=int(value)
            if recorded<0:
                raise ValueError
        except (TypeError,ValueError):
            raise WalletOperationError("Bot candle journal is invalid.") from None
        return recorded>=candle

    def reserve_bot(self,key,market_hash,candle,prepared,side):
        with self._write_lock():
            if side not in ("BUY","SELL") or (prepared.network,prepared.account)!=key:
                raise WalletOperationError("Invalid bot journal scope.")
            if key in self or self.bot_candle_seen(key,market_hash,candle):
                raise WalletOperationError("A transaction or this candle is already reserved.")
            self.setitem_locked(key,(prepared.tx_hash,prepared.expires))
            self.mark_intent_locked(key,"SUBMISSION_REQUESTED","bot_"+side.lower())
            self.settings.setValue("bot_candle/"+"/".join(key)+"/"+market_hash,candle)
            self._sync()

    def reserve_direct_order(self,key,prepared,kind):
        """Atomically claim an order before dispatch, including the same hash."""
        with self._write_lock():
            if kind not in ("buy","sell","market_buy","market_sell","amend","cancel") or (prepared.network,prepared.account)!=key:
                raise WalletOperationError("Invalid order scope.")
            if key in self:
                raise WalletOperationError("An operation is already pending. Check its ledger status first.")
            self.setitem_locked(key,(prepared.tx_hash,prepared.expires))
            self.mark_intent_locked(key,"SUBMISSION_REQUESTED",kind)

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
        with self._write_lock():
            return self.setitem_locked(key,value)

    def setitem_locked(self,key,value):
        self._sync()
        try:
            tx_hash,expires=value
            validate_identity(*key,tx_hash,expires)
        except (ValueError,TypeError,WalletOperationError):
            raise WalletOperationError("Invalid pending transaction identity.") from None
        previous=self.evidence(key,tx_hash)
        if previous is not None and previous.terminal:
            raise WalletOperationError("The reviewed hash already has terminal evidence; no replay allowed.")
        if self.settings.contains(self._name(key)) and self[key]!=value:
            raise WalletOperationError("Another operation is pending for this account.")
        self.settings.setValue(self._name(key),json.dumps(value))
        self._sync()

    def pop(self,key,default=None):
        with self._write_lock():
            return self.pop_locked(key,default)

    def pop_locked(self,key,default=None):
        self._sync()
        self.settings.remove(self._name(key))
        self.settings.remove(self._intent_name(key))
        self._sync()


class WalletOperationDialog(QDialog):
    def __init__(self, parent, controller, kind, *, code="", issuer="", pool_id="", first="XLM", second="", selected_offer=None, quantity="", limit_price="", auto_place=False, market_order=None, reconcile_only=False):
        super().__init__(parent)
        self.controller, self.kind = controller, kind
        self.direct_order=kind in ("buy","sell")
        self.reconcile_only=reconcile_only
        self.market_order=market_order
        if market_order is not None and (not self.direct_order or not isinstance(market_order,MarketIntent)):
            raise WalletOperationError("Invalid manual market intent.")
        self.order_type="market" if market_order is not None else "limit"
        self._direct_signer=None
        self._direct_terms=None
        if auto_place and not self.direct_order:
            raise WalletOperationError("Automatic placement is only supported for explicit order clicks.")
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
                             "buy":f"{self.order_type.title()} buy", "sell":f"{self.order_type.title()} sell", "amend":"Amend offer", "cancel":"Cancel offer"}[kind])
        self.resize(580,440) if self.direct_order else self.resize(820,720)
        layout=QVBoxLayout(self)
        heading=QLabel(f"{self.network.upper()} · {self.account}")
        heading.setWordWrap(True)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(heading)
        notice=QLabel(
            "Execute a price-bounded atomic market conversion with your active signing session. No resting offer."
            if self.market_order is not None else
            "Place this price-bounded limit order using your active signing session. "
            "It may fill immediately, partially, or remain open. Open offers can fill after logout."
            if self.direct_order else
            "Prepare and inspect the exact transaction. Sign using your authorized local session or your external wallet. Never paste a secret seed here.")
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
        if self.market_order is not None:
            # The clicked ticket is immutable; no silent requote or editing the order here.
            entries=tuple((k,("Observed price (quote/base)" if k=="price" else n),
                           f"{market_order.price.ratio[0]}/{market_order.price.ratio[1]}" if k=="price" else v)
                          for k,n,v in entries)
        for key,name,value in entries:
            self.fields[key]=QLineEdit(value)
            if key in ("minimum_a","minimum_b"):
                self.fields[key].setToolTip(first if key=="minimum_a" else second)
            if self.market_order is not None or (kind in ("buy","sell") and key in ("first","second")):
                self.fields[key].setReadOnly(True)
            form.addRow(name,self.fields[key])
        layout.addLayout(form)
        self.prepare=QPushButton(f"Place {self.order_type} {kind}" if self.direct_order else "Prepare unsigned transaction")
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
        self.local_submit=QPushButton("Authorize && submit with session")
        self.local_submit.setEnabled(False)
        self.local_submit.clicked.connect(self._submit_local)
        self.check=QPushButton("Check ledger confirmation")
        self.check.setEnabled(False)
        self.check.clicked.connect(self._check)
        self.close_button=QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        for button in (self.local_submit,self.submit,self.check,self.close_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.status=QLabel("No transaction prepared.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        if self.direct_order:
            # Standard Buy/Sell never exposes raw envelopes or signing prompts.
            for widget in (self.copy,self.signed,self.submit,self.local_submit):
                widget.hide()
            if auto_place or reconcile_only:
                self.prepare.hide()
                for field in self.fields.values():
                    field.setReadOnly(True)
                    form.labelForField(field).hide()
                    field.hide()
                if auto_place:
                    price_display=(f"{market_order.price.ratio[0]}/{market_order.price.ratio[1]}"
                                   if market_order is not None else limit_price)
                    self.summary.setPlainText(
                        f"{self.order_type.title()} {kind.upper()}\n"
                        f"Base: {first}\nQuote: {second}\n"
                        f"Quantity: {quantity}\nPrice (quote/base): {price_display}\n"
                        "Checking ledger, reserves and spendable balance…")
            if reconcile_only:
                self.setWindowTitle("Check outstanding transaction")
                notice.setText("Read-only ledger reconciliation. No new order can be placed here.")
            self.summary.setPlaceholderText("Order details, fees and ledger confirmation appear here.")
            self.status.setText("No outstanding transaction found." if reconcile_only else "Ready to place order.")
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
        self.session_timer=QTimer(self)
        self.session_timer.timeout.connect(self._update_local_signing)
        self.session_timer.start(1000)
        self._update_local_signing()
        if auto_place and self.prepare.isEnabled():
            self._prepare()

    def _local_session(self):
        signer=getattr(self.controller,"signing_session",None)
        if signer is not None and self._current():
            permit=getattr(signer,"permits_manual_order",None)
            if self.direct_order and callable(permit) and permit(*self.key):
                return signer
            if (not self.direct_order and signer.permits(*self.key)
                    and (self.network!="mainnet" or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1")):
                return signer
        return None

    def _update_local_signing(self):
        signer=self._local_session()
        if self.direct_order:
            self.prepare.setEnabled(False)
            if self.reconcile_only:
                self.local_submit.setEnabled(False)
                return
            # Do not unlock a prepared or outstanding transaction merely because
            # a new session appears. An explicit new click is required.
            if not self.busy and not self.attempted and self.prepared is None:
                try:
                    pending=self.key in self.registry
                except WalletOperationError:
                    pending=True
                self.prepare.setEnabled(signer is not None and not pending)
                if signer is None and not pending and self._current():
                    self.status.setText("Enable trading in the connected workspace to place an order."
                        if self.network!="mainnet" or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1"
                        else "Enable trading and authorize real Mainnet Buy / Sell for this session.")
            self.local_submit.setEnabled(False)
            return
        self.local_submit.setEnabled(bool(signer is not None and self.prepared is not None
                                          and not self.busy and not self.attempted))
        self.local_submit.setToolTip(
            "Confirm and sign the exact reviewed transaction with your current session."
            if signer is not None else "No eligible local signing session. Enable trading in the workspace or use your external wallet.")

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
        self.check.setEnabled(not value and (pending or (self.prepared is not None and not self.direct_order)))
        self.copy.setEnabled(not self.direct_order and not value and self.prepared is not None and not self.attempted)
        allow=self.network!="mainnet" or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1"
        self.submit.setEnabled(not self.direct_order and not value and self.prepared is not None and not self.attempted and allow)
        self.signed.setEnabled(self.submit.isEnabled())
        self._update_local_signing()

    def _prepare(self):
        if self.reconcile_only or not self._current() or self.busy or self.attempted or (self.direct_order and self.prepared is not None):
            return
        if self.direct_order:
            self._direct_signer=self._local_session()
            if self._direct_signer is None:
                self.status.setText("An active authorized signing session is required. No order placed.")
                return
        try:
            if self.key in self.registry:
                self.status.setText("Reconcile the outstanding transaction before preparing another.")
                return
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        values={k:v.text().strip() for k,v in self.fields.items()}
        if self.market_order is not None:
            q=self.market_order.price
            try:
                self.market_order.validate()
                if (q.network,q.account)!=self.key or (q.side,q.base,q.quote)!=(self.kind,values["first"],values["second"]) or self.market_order.quantity!=amount(values["quantity"]):
                    raise WalletOperationError("Market order does not match the clicked ticket.")
            except WalletOperationError as exc:
                self.status.setText(str(exc))
                return
            self.action="prepare"
            self._lock_inputs()
            self._busy(True)
            self.status.setText("Checking market order balances, fees and price bound…")
            self.query.submit(lambda:self._safe(lambda:prepare_market(self.market_order)))
            return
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
            self._direct_terms=args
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
        if not self.direct_order and self.prepared is not None and self._current():
            try:
                self.registry[self.key]=(self.prepared.tx_hash,self.prepared.expires)
                self.registry.mark_intent(self.key,"EXPORTED_UNSIGNED",self.kind)
            except WalletOperationError as exc:
                self.status.setText(str(exc))
                return
            QApplication.clipboard().setText(self.prepared.xdr)
            self.status.setText("Unsigned XDR copied. Inspect and sign in your wallet, then submit there or paste the signed XDR here. Check ledger status before another attempt.")

    def _submission_ready(self):
        return (self._current() and self.prepared is not None and not self.busy and not self.attempted
                and (self._local_session() is not None if self.direct_order else
                     self.network!="mainnet" or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1"))

    def _confirm(self, local=False):
        return QMessageBox.question(self,"Confirm network submission",
            f"{'Sign and submit' if local else 'Submit the signed transaction'} on {self.network.upper()}?\n"
            f"{self.prepared.tx_hash}\nThis may change reserves, balances and open offers.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

    def _submit_local(self):
        signer=self._local_session()
        if signer is None or not self._submission_ready():
            return
        if self.direct_order and self._direct_signer is not signer:
            self.status.setText("Signing session changed. No order placed.")
            return
        if not self.direct_order and not self._confirm(local=True):
            self.status.setText("Cancelled. No signature or submission made.")
            return
        if self._local_session() is not signer or not self._submission_ready():
            self.status.setText("Signing session changed or expired. No submission made.")
            return
        try:
            if self.market_order is not None:
                signed=signer.sign_market(self.prepared,self.market_order)
            elif self.direct_order:
                signed=signer.sign_limit(self.prepared,self._direct_terms)
            else:
                signed=signer.sign_reviewed(self.prepared,self.kind)
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        self._start_submission(signed,signer=signer)

    def _submit(self):
        if self.direct_order or not self._submission_ready():
            return
        raw=self.signed.toPlainText().strip()
        self.signed.clear()
        try:
            signed=validate_signed(self.prepared,raw)
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        if not self._confirm():
            self.status.setText("Cancelled. No submission made.")
            return
        self._start_submission(signed)

    def _start_submission(self,signed,*,signer=None):
        if (not self._submission_ready() or (signer is not None and self._local_session() is not signer)
                or (self.direct_order and (signer is None or signer is not self._direct_signer))):
            self.status.setText("Account or submission permission changed. No submission made.")
            return
        try:
            if self.direct_order:
                self.registry.reserve_direct_order(self.key,self.prepared,"market_"+self.kind if self.market_order is not None else self.kind)
            else:
                self.registry[self.key]=(self.prepared.tx_hash,self.prepared.expires)
                self.registry.mark_intent(self.key,"SUBMISSION_REQUESTED",self.kind)
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        self.attempted=True
        prepared=self.prepared
        self.action="submit"
        self._busy(True)
        self.status.setText("Submitting order and checking the ledger. Do not retry."
                            if self.direct_order else "Checking exact signed envelope and ledger. Do not retry.")
        def submit_then_observe():
            if self.direct_order:
                signer.submit_manual_order(prepared,signed,terms=self._direct_terms,intent=self.market_order,
                                           current=lambda: self._current() and self._local_session() is signer)
                return observe_execution(prepared.network,prepared.account,prepared.tx_hash,prepared.expires)
            if signer is not None:
                # No key is passed to the provider; verify fresh authority and
                # sequence, then check revocation again before any POST.
                verify_local_submission(prepared)
                if self._local_session() is not signer:
                    raise WalletOperationError("Signing session changed. No submission made; reconcile the hash.")
            if not self._current():
                raise WalletOperationError("Account changed. No submission made; reconcile the hash.")
            submit_signed(prepared,signed)
            return observe_execution(prepared.network,prepared.account,prepared.tx_hash,prepared.expires)
        self.query.submit(lambda:self._safe(submit_then_observe))

    def _check(self):
        if not self._current() or self.busy:
            return
        try:
            if self.key in self.registry:
                tx_hash,expires=self.registry[self.key]
            elif self.prepared is not None and not self.direct_order:
                tx_hash,expires=self.prepared.tx_hash,self.prepared.expires
                self.registry[self.key]=(tx_hash,expires)
                self.registry.mark_intent(self.key,"CHECK_ONLY",self.kind)
            else:
                return
        except WalletOperationError as exc:
            self.status.setText(str(exc))
            return
        self.action="check"
        network,account=self.network,self.account
        self._busy(True)
        self.query.submit(lambda:self._safe(lambda:observe_execution(network,account,tx_hash,expires)))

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
                if not self.direct_order:
                    self.prepare.setEnabled(True)
                else:
                    self._update_local_signing()
                for field in self.fields.values():
                    field.setEnabled(True)
                return
            self.prepared=value
            self.summary.setPlainText(value.summary+f"\n\nTransaction hash: {value.tx_hash}\nExpires: {datetime.fromtimestamp(value.expires,timezone.utc):%Y-%m-%d %H:%M:%S} UTC")
            self._busy(False)
            if self.direct_order:
                if (self._direct_signer is None or self._local_session() is not self._direct_signer
                        or (value.network,value.account)!=self.key):
                    self.status.setText("Signing session changed or expired. No order placed. Close and enable trading again.")
                    return
                self._submit_local()
                return
            self.status.setText("Prepared. Review the exact transaction, then authorize using your local session."
                if self.local_submit.isEnabled() else "Prepared unsigned XDR. Review and sign externally." if self.submit.isEnabled()
                else "Prepared unsigned XDR. Mainnet app submission requires opt-in; sign and submit with your trusted wallet.")
            return
        if isinstance(value,ExecutionEvidence):
            try:
                state=self.registry.record_observation(self.key,value)
            except WalletOperationError as exc:
                self.status.setText(str(exc)+" · No retry allowed.")
                return
        else:
            state="UNCONFIRMED"
        if state in ("CONFIRMED","FAILED_ON_LEDGER","EXPIRED_NOT_FOUND"):
            self.attempted=True
            self.prepared=None
            self._busy(False)
            self.status.setText(state.replace("_"," ")+" · refresh account data or close.")
            if state=="CONFIRMED":
                self.controller.bot.refresh_public_records()
                if self.market_order is not None:
                    self.status.setText("CONFIRMED ON LEDGER · atomic market conversion. Refresh wallet balances and Trade History for actual fill amounts.")
                elif self.kind in ("buy","sell","amend","cancel"):
                    self.status.setText("CONFIRMED ON LEDGER · not a fill confirmation. Refresh Active Offers and Trade History.")
        else:
            self.status.setText((message or (value.detail if isinstance(value,ExecutionEvidence) else "UNCONFIRMED"))+" · do not submit another transaction; check the hash again.")

    def reject(self):
        if not self.busy:
            self.signed.clear()
            super().reject()

