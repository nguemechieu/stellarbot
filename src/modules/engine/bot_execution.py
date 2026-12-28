"""Funded, time-bounded autonomous Stellar conversions; no resting orders."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_DOWN
from os import environ
from time import time
import hashlib

from stellarbot_app.dex_orders import _pair
from stellarbot_app.research import StrategySpec, ResearchError
from stellarbot_app.dex_conversion import prepare_atomic_conversion, verify_atomic_conversion
from stellarbot_app.market_watchlist import scan_watchlist, pair_text
from stellarbot_app.wallet_operations import (
    WalletOperationError, amount, _context, submit_signed,
)
from stellarbot_app.execution_monitor import observe_execution
from src.modules.engine.session_signing import verify_local_submission

STROOP=Decimal("0.0000001")


def network_allowed(network):
    return network=="testnet" or (network=="mainnet"
        and environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")=="1"
        and environ.get("STELLARBOT_ENABLE_MAINNET_BOT")=="1")


@dataclass(frozen=True)
class BotMandate:
    network: str
    account: str
    base: str
    quote: str
    quantity: str
    quote_cap: str
    slippage_bps: int
    max_orders: int
    expires: int
    strategy: StrategySpec | None = None

    def validate(self, now=None):
        now=int(time()) if now is None else now
        if not network_allowed(self.network):
            raise WalletOperationError("Network automatic execution is disabled.")
        if self.strategy is not None:
            try:
                if not isinstance(self.strategy, StrategySpec):
                    raise ResearchError("Invalid assigned strategy.")
                self.strategy.validate()
            except ResearchError as exc:
                raise WalletOperationError(str(exc)) from None
        pair=_pair(self.account,self.base,self.quote)
        if (type(self.slippage_bps) is not int or not 1<=self.slippage_bps<=100
                or type(self.max_orders) is not int or not 1<=self.max_orders<=5
                or type(self.expires) is not int or not now<self.expires<=now+900):
            raise WalletOperationError("Invalid or expired trading mandate.")
        return pair,amount(self.quantity),amount(self.quote_cap)


@dataclass(frozen=True)
class BotIntent:
    mandate: BotMandate
    side: str
    candle: int
    quantity: Decimal
    quote_bound: Decimal


def build_intent(mandate, side, candle, close, *, getter=None, now=None):
    now=int(time()) if now is None else now
    pair,quantity,cap=mandate.validate(now)
    if (side not in ("BUY","SELL") or type(candle) is not int
            or candle!=now//3600*3600-3600):
        raise WalletOperationError("Only the latest completed hourly signal may trade.")
    try:
        price=Decimal(str(close))
        if not price.is_finite() or price<=0:
            raise ValueError
        fraction=Decimal(mandate.slippage_bps)/10000
        bound=(quantity*price*(1+fraction if side=="BUY" else 1-fraction)).quantize(
            STROOP,rounding=ROUND_CEILING if side=="BUY" else ROUND_DOWN)
        if bound<=0 or quantity*price>cap or bound>cap:
            raise ValueError
    except (InvalidOperation,ValueError,ArithmeticError):
        raise WalletOperationError("Signal price or quantity exceeds the mandate quote cap.") from None
    book=scan_watchlist(mandate.network,[pair],getter=getter)
    row=book.rows[0]
    if (row.state!="READY" or row.bid is None or row.ask is None
            or row.observed_at is None or not 0<=(datetime.now(timezone.utc)-row.observed_at).total_seconds()<=30
            or book.network!=mandate.network or row.pair!=pair_text(pair) or row.spread_bps is None
            or row.spread_bps>mandate.slippage_bps):
        raise WalletOperationError("Current two-sided market evidence is unavailable or spread too wide.")
    reference=row.ask if side=="BUY" else row.bid
    if abs(reference-price)/price>fraction:
        raise WalletOperationError("Current market price moved outside the reviewed slippage limit.")
    return BotIntent(mandate,side,candle,quantity,bound)


def prepare_conversion(intent, *, getter=None):
    m=intent.mandate
    (base,quote),qty,cap=m.validate()
    if intent.side not in ("BUY","SELL") or qty!=intent.quantity or not 0<intent.quote_bound<=cap:
        raise WalletOperationError("Conversion exceeds authorized limits.")
    return prepare_atomic_conversion(m.network,m.account,intent.side,m.base,m.quote,qty,
        intent.quote_bound,m.expires,f"Bot {intent.side}: {m.base} / {m.quote}; base {qty}; quote bound {intent.quote_bound}",
        getter=getter,context_reader=_context)


def verify_conversion(prepared,intent):
    m=intent.mandate
    _,qty,cap=m.validate()
    if (intent.candle!=int(time())//3600*3600-3600 or intent.quantity!=qty
            or not 0<intent.quote_bound<=cap):
        raise WalletOperationError("The conversion differs from the authorized intent.")
    verify_atomic_conversion(prepared,m.network,m.account,intent.side,m.base,m.quote,qty,
        intent.quote_bound,m.expires)


class BotExecutor:
    """One in-memory grant, shared pending journal; uncertain results stop trading."""
    def __init__(self, mandate, signer, alive, *, journal_factory):
        mandate.validate()
        self.mandate=mandate
        self._signer=signer
        self._alive=alive
        self._journal_factory=journal_factory
        self.attempts=0

    def active(self):
        m=self.mandate
        return (self._alive() and network_allowed(m.network) and int(time())<m.expires
                and self.attempts<m.max_orders and self._signer.permits(m.network,m.account))

    def run(self, side, candle, close):
        m=self.mandate
        if not self.active():
            raise WalletOperationError("Bot authorization ended.")
        key=(m.network,m.account)
        journal=self._journal_factory()
        market_hash=hashlib.sha256((m.base+"|"+m.quote).encode()).hexdigest()
        if key in journal:
            raise WalletOperationError("Pending transaction requires reconciliation.")
        if journal.bot_candle_seen(key,market_hash,candle):
            return None,"Signal already processed"
        intent=build_intent(m,side,candle,close)
        prepared=prepare_conversion(intent)
        verify_local_submission(prepared)
        if not self.active():
            raise WalletOperationError("Bot authorization ended before signing.")
        signed=self._signer.sign_bot(prepared,intent)
        # Atomic local reservation also blocks concurrent manual instructions.
        journal.reserve_bot(key,market_hash,candle,prepared,side)
        self.attempts+=1
        if not (self._alive() and network_allowed(m.network) and int(time())<m.expires
                and self._signer.permits(m.network,m.account)):
            raise WalletOperationError("Authorization revoked before submission. Reconcile the reserved hash.")
        submit_signed(prepared,signed)
        evidence=observe_execution(m.network,m.account,prepared.tx_hash,prepared.expires)
        state=journal.record_observation(key,evidence)
        if state!="CONFIRMED":
            raise WalletOperationError(f"{state}: bot stopped; review transaction status before further trading.")
        return prepared,state
