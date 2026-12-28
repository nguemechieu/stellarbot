"""Read-only price evidence and a manual market intent bound to that visible quote."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction

from stellarbot_app.dex_orders import _pair, order_price
from stellarbot_app.dex_conversion import prepare_atomic_conversion, verify_atomic_conversion
from stellarbot_app.market_watchlist import read_verified_depth, pair_text
from stellarbot_app.wallet_operations import MAX_AMOUNT, PASSPHRASES, WalletOperationError, amount

QUOTE_SECONDS=30
DEFAULT_SLIPPAGE_BPS=50
STROOP=Decimal("0.0000001")


@dataclass(frozen=True)
class OrderQuote:
    network: str
    account: str
    base: str
    quote: str
    side: str
    ratio: tuple[int,int]
    observed_at: datetime
    ledger_closed_at: datetime
    bid_ratio: tuple[int,int] | None = None
    ask_ratio: tuple[int,int] | None = None

    def validate(self,now=None):
        now=datetime.now(timezone.utc) if now is None else now
        if self.network not in PASSPHRASES or self.side not in ("buy","sell"):
            raise WalletOperationError("Invalid quote scope.")
        _pair(self.account,self.base,self.quote)
        try:
            n,d=self.ratio
            if (type(n) is not int or type(d) is not int or not 0<n<2**31 or not 0<d<2**31
                    or not 0<=(now-self.observed_at).total_seconds()<=QUOTE_SECONDS
                    or not -5<=(now-self.ledger_closed_at).total_seconds()<=QUOTE_SECONDS):
                raise ValueError
        except (ValueError,TypeError,AttributeError,OverflowError):
            raise WalletOperationError("Market price is stale or invalid. Refresh the quote.") from None
        return Fraction(n,d)

    @property
    def deadline(self):
        return int(min(self.observed_at.timestamp(),self.ledger_closed_at.timestamp())+QUOTE_SECONDS)

    def exact_limit(self):
        ratio=self.validate()
        with localcontext() as ctx:
            ctx.prec=50
            decimal=Decimal(ratio.numerator)/Decimal(ratio.denominator)
        raw=format(decimal,"f")
        if "." in raw:
            raw=raw.rstrip("0").rstrip(".")
        try:
            if Fraction(decimal)==ratio:
                order_price(raw)
                return raw
        except WalletOperationError:
            pass
        return f"{ratio.numerator}/{ratio.denominator}"


def read_order_quote(network,account,side,base,quote,*,getter=None,now=None):
    pair=_pair(account,base,quote)
    now=(lambda:datetime.now(timezone.utc)) if now is None else now
    if side not in ("buy","sell"):
        raise WalletOperationError("Choose a side.")
    report=read_verified_depth(network,pair,getter=getter,now=now)
    bid=max((p for p,_ in report.bids),default=None)
    ask=min((p for p,_ in report.asks),default=None)
    selected=ask if side=="buy" else bid
    if (report.network!=network or report.pair!=pair_text(pair) or selected is None
            or (ask is not None and bid is not None and ask<bid)):
        raise WalletOperationError("No current executable-side book price. Refresh or enter a manual limit.")
    ratio=(selected.numerator,selected.denominator)
    result=OrderQuote(network,account,base,quote,side,ratio,report.observed_at,report.ledger_closed_at,
                      (bid.numerator,bid.denominator) if bid is not None else None,
                      (ask.numerator,ask.denominator) if ask is not None else None)
    result.validate(now())
    return result


@dataclass(frozen=True)
class MarketIntent:
    price: OrderQuote
    quantity: Decimal
    slippage_bps: int
    quote_bound: Decimal

    @property
    def deadline(self):
        return self.price.deadline

    def validate(self,now=None):
        expected=market_intent(self.price,format(self.quantity,"f"),self.slippage_bps,now=now)
        if expected!=self:
            raise WalletOperationError("Market order terms changed. Refresh and place again.")
        return self


def market_intent(price,quantity,slippage_bps=DEFAULT_SLIPPAGE_BPS,*,now=None):
    if not isinstance(price,OrderQuote) or type(slippage_bps) is not int or not 1<=slippage_bps<=100:
        raise WalletOperationError("Choose market slippage between 0.01% and 1%.")
    ratio=price.validate(now)
    qty=amount(quantity)
    # Bound in integer stroops. Round in the user's favor (no implicit extra slippage).
    raw=Fraction(qty)*ratio*Fraction(10000+slippage_bps if price.side=="buy" else 10000-slippage_bps,10000)*10_000_000
    stroops=(raw.numerator//raw.denominator if price.side=="buy"
             else -(-raw.numerator//raw.denominator))
    bound=Decimal(stroops)*STROOP
    if not 0<bound<=MAX_AMOUNT:
        raise WalletOperationError("Market order notional is outside Stellar's supported range.")
    return MarketIntent(price,qty,slippage_bps,bound)


def prepare_market(intent,*,getter=None,context_reader=None):
    intent.validate()
    q=intent.price
    label="Maximum quote spend" if q.side=="buy" else "Minimum quote receive"
    summary=(f"Market {q.side.upper()} · {q.base} / {q.quote}\n"
             f"Base quantity: {intent.quantity}\n"
             f"Observed side price: {q.ratio[0]}/{q.ratio[1]}\n"
             f"{label}: {intent.quote_bound}\n"
             f"Maximum slippage: {Decimal(intent.slippage_bps)/100}%\n"
             "Spot conversion is atomic and price bounded; no resting offer. "
             "Insufficient liquidity or a moved price causes ledger rejection.")
    result=prepare_atomic_conversion(q.network,q.account,q.side.upper(),q.base,q.quote,
        intent.quantity,intent.quote_bound,intent.deadline,summary,getter=getter,context_reader=context_reader)
    intent.validate()
    return result


def verify_market_intent(prepared,intent):
    intent.validate()
    q=intent.price
    verify_atomic_conversion(prepared,q.network,q.account,q.side.upper(),q.base,q.quote,
        intent.quantity,intent.quote_bound,intent.deadline)
