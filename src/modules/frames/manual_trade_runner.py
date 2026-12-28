"""One explicit manual order action; all network work and ledger tracking off the UI thread."""
from dataclasses import dataclass
from PySide6.QtCore import QObject, Signal

from src.modules.frames.workspace_ui import LatestQuery
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from stellarbot_app.dex_orders import prepare_limit, prepare_amend, prepare_cancel
from stellarbot_app.dex_market import prepare_market
from stellarbot_app.execution_monitor import observe_execution
from stellarbot_app.wallet_operations import WalletOperationError


@dataclass(frozen=True)
class ManualTradeResult:
    state: str
    error: str = ""
    attempted: bool = False


def _outcome(evidence, journal, scope):
    state=journal.record_observation(scope,evidence)
    if state=="CONFIRMED":
        return ManualTradeResult(state,attempted=True)
    if state=="FAILED_ON_LEDGER":
        return ManualTradeResult(state,"Order transaction was rejected on the ledger. See trade activity.",True)
    if state=="EXPIRED_NOT_FOUND":
        return ManualTradeResult(state,"Order expired without a verified ledger transaction. Review before placing a new order.",True)
    return ManualTradeResult(state,"Order outcome is unconfirmed. Check the outstanding transaction before placing another.",True)


def execute_order(scope, signer, current, *, terms=None, intent=None, offer_change=None):
    """Prepare, sign, reserve and dispatch one exact click; no automatic resubmission."""
    reserved=False
    try:
        if not current() or signer is None or not signer.permits_manual_order(*scope):
            raise WalletOperationError("Trading authorization is not active for this wallet.")
        if sum(x is not None for x in (terms,intent,offer_change))!=1:
            raise WalletOperationError("Select one exact order.")
        journal=PendingOperationJournal()
        if scope in journal:
            raise WalletOperationError("An outstanding transaction must be checked before placing another order.")
        if terms is not None:
            prepared=prepare_limit(*scope,*terms)
            signer_kind=terms[0]
        elif intent is not None:
            if (intent.price.network,intent.price.account)!=scope:
                raise WalletOperationError("Market order wallet scope changed.")
            prepared=prepare_market(intent)
            signer_kind="market_"+intent.price.side
        else:
            signer_kind,selected,*values=offer_change
            if signer_kind=="amend":
                prepared=prepare_amend(*scope,selected,*values)
            elif signer_kind=="cancel" and not values:
                prepared=prepare_cancel(*scope,selected)
            else:
                raise WalletOperationError("Invalid offer change.")
        if not current() or (prepared.network,prepared.account)!=scope:
            raise WalletOperationError("Trading session changed. No order was submitted.")
        if terms is not None:
            signed=signer.sign_limit(prepared,terms)
        elif intent is not None:
            signed=signer.sign_market(prepared,intent)
        else:
            signed=signer.sign_offer_change(prepared,offer_change)
        journal.reserve_direct_order(scope,prepared,signer_kind)
        reserved=True
        signer.submit_manual_order(prepared,signed,terms=terms,intent=intent,offer_change=offer_change,current=current)
        # Even if the originating panel closes, record the exact public evidence.
        result=observe_execution(*scope,prepared.tx_hash,prepared.expires)
        return _outcome(result,journal,scope)
    except WalletOperationError as exc:
        if reserved:
            return ManualTradeResult("UNCONFIRMED",f"{exc} Check the outstanding transaction before retrying.",True)
        return ManualTradeResult("BLOCKED",str(exc),False)
    except Exception:
        return ManualTradeResult("UNCONFIRMED" if reserved else "BLOCKED",
            "Order outcome unavailable. Check the outstanding transaction before retrying."
            if reserved else "Order could not be prepared. Verify wallet, market and connection.",reserved)


def reconcile_order(scope):
    try:
        journal=PendingOperationJournal()
        if scope not in journal:
            return ManualTradeResult("NO_PENDING")
        digest,expires=journal[scope]
        return _outcome(observe_execution(*scope,digest,expires),journal,scope)
    except WalletOperationError as exc:
        return ManualTradeResult("UNCONFIRMED",str(exc),True)
    except Exception:
        return ManualTradeResult("UNCONFIRMED","Ledger evidence unavailable. Do not submit another transaction.",True)


class ManualTradeRunner(QObject):
    """A UI observer, not the owner of committed transaction tracking."""
    finished=Signal(object)

    def __init__(self,parent,controller,bot):
        super().__init__(parent)
        self.controller,self.bot=controller,bot
        self.scope=(controller.network,controller.account_id)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self.busy=False

    def online(self):
        controller=self.controller
        return (controller.bot is self.bot and (controller.network,controller.account_id)==self.scope
                and not getattr(controller,"offline",False) and not getattr(controller,"_closing",False))

    def start(self,*,terms=None,intent=None,offer_change=None):
        if self.busy or not self.online():
            return False
        signer=getattr(self.controller,"signing_session",None)
        controller,bot,scope=self.controller,self.bot,self.scope
        def current():
            return (controller.bot is bot and (controller.network,controller.account_id)==scope
                    and not getattr(controller,"offline",False) and not getattr(controller,"_closing",False)
                    and getattr(controller,"signing_session",None) is signer)
        self.busy=True
        self.query.submit(lambda:execute_order(scope,signer,current,terms=terms,intent=intent,offer_change=offer_change))
        return True

    def check(self):
        if self.busy or not self.online():
            return False
        scope=self.scope
        self.busy=True
        self.query.submit(lambda:reconcile_order(scope))
        return True

    def _complete(self,value,error):
        self.busy=False
        if not isinstance(value,ManualTradeResult) or error:
            value=ManualTradeResult("UNCONFIRMED","Order outcome unavailable. Check the ledger before retrying.",True)
        if self.online() and value.state in ("CONFIRMED","FAILED_ON_LEDGER"):
            try:
                self.bot.refresh_public_records()
            except Exception:
                # Ledger observation is durable; a failed display refresh is not an order rejection.
                pass
        self.finished.emit(value)
