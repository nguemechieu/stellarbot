"""Read-only exact-market discovery and bounded Stellar SDEX watchlist."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext, InvalidOperation
from fractions import Fraction
import json
import re
from time import monotonic

import requests

from stellarbot_app.market_labels import pair_key
from stellarbot_app.wallet_operations import (
    PASSPHRASES, WalletOperationError, _decimal, _get, _integer, asset,
    asset_text, parse_asset,
)

MAX_WATCH = 8
SCAN_SECONDS = 45
MAX_CROSS_ASSETS = 24
MAX_AGE_SECONDS = 120


def terminal_pairs(pairs):
    """Keep original catalog pairs, add bounded directed cross pairs.

    This is a manual terminal catalog, not a strategy universe. Exact manual
    markets can be added separately when an asset is outside the cross cap.
    """
    result = {}
    assets = {}
    for pair in pairs:
        a, b = pair
        if a == b:
            continue
        result.setdefault(pair_key(pair), tuple(pair))
        for value in pair:
            assets.setdefault(asset_text(value), value)
    cross = list(assets.values())[:MAX_CROSS_ASSETS]
    for a in cross:
        for b in cross:
            if a != b:
                result.setdefault(pair_key((a,b)), (a,b))
    return tuple(result.values())


def exact_pair(base, quote):
    a, b = parse_asset(base), parse_asset(quote)
    if a == b:
        raise WalletOperationError("Choose two different exact assets.")
    return a, b


def pair_text(pair):
    return tuple(asset_text(value) for value in pair)


def load_watchlist(raw, catalog):
    """Decode the same bounded account/network watchlist for dialog and desk."""
    if raw is None:
        return list(catalog[:4])
    try:
        if not isinstance(raw,str) or len(raw)>2000:
            raise ValueError
        rows=json.loads(raw)
        if not isinstance(rows,list) or len(rows)>MAX_WATCH:
            raise ValueError
        result=[]
        seen=set()
        for row in rows:
            if not isinstance(row,list) or len(row)!=2:
                raise ValueError
            pair=exact_pair(*row)
            if pair_text(pair) not in seen:
                seen.add(pair_text(pair))
                result.append(pair)
        return result
    except (ValueError,TypeError):
        return []


def _asset_row(row):
    if not isinstance(row,dict):
        raise WalletOperationError("Missing order book asset identity.")
    kind = row.get("asset_type")
    if kind == "native":
        return "XLM"
    if kind not in ("credit_alphanum4","credit_alphanum12"):
        raise WalletOperationError("Unsupported order book asset type.")
    value = asset(row.get("asset_code"),row.get("asset_issuer"))
    if (len(value.code)<=4)!=(kind=="credit_alphanum4"):
        raise WalletOperationError("Order book asset type mismatch.")
    return asset_text(value)


def _params(pair,limit=1):
    if type(limit) is not int or not 1<=limit<=20:
        raise WalletOperationError("Unsupported book depth.")
    result={"limit":limit}
    for prefix,value in zip(("selling_","buying_"),pair):
        kind="native" if value.is_native() else "credit_alphanum4" if len(value.code)<=4 else "credit_alphanum12"
        result[prefix+"asset_type"]=kind
        if not value.is_native():
            result[prefix+"asset_code"]=value.code
            result[prefix+"asset_issuer"]=value.issuer
    return result


def levels(payload, key):
    """Use Horizon's precise rational price, not its rounded 7-place string."""
    raw=payload.get(key)
    if not isinstance(raw,list) or len(raw)>20:
        raise ValueError("Invalid book levels")
    result=[]
    for row in raw:
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,12})?",row[k]) for k in ("price","amount")):
            raise ValueError("Invalid level fields")
        rounded,amount=Decimal(row["price"]),Decimal(row["amount"])
        if not rounded.is_finite() or rounded<0 or not amount.is_finite() or amount<0:
            raise ValueError("Invalid price or amount")
        ratio=row.get("price_r")
        if ratio is not None:
            if not isinstance(ratio,dict):
                raise ValueError("Invalid exact price")
            n,d=ratio.get("n"),ratio.get("d")
            if type(n) is not int or type(d) is not int or not 0<n<2**31 or not 0<d<2**31:
                raise ValueError("Invalid exact price")
            price=Fraction(n,d)
            # The response's displayed decimal may round to zero. Reject a
            # contradicting decimal rather than allowing it to override price_r.
            if abs(price-Fraction(rounded))>Fraction(1,10**7):
                raise ValueError("Conflicting price evidence")
        else:
            # Older clients/fixtures may only expose a decimal.
            if rounded<=0:
                raise ValueError("Missing exact positive price")
            price=Fraction(rounded)
        if amount>0:
            result.append((price,amount))
    return result



def _best(rows):
    if not isinstance(rows,list) or len(rows)>1:
        raise WalletOperationError("Invalid top-of-book response.")
    if not rows:
        return None
    row=rows[0]
    if not isinstance(row,dict) or not isinstance(row.get("price_r"),dict):
        raise WalletOperationError("Missing exact market price.")
    n,d=(_integer(row["price_r"].get(k)) for k in ("n","d"))
    # Horizon aggregates bids/asks; amount must be positive, but is not used
    # as a cross-market volume signal.
    if not 0<n<2**31 or not 0<d<2**31 or _decimal(row.get("amount"))<=0:
        raise WalletOperationError("Invalid market level.")
    return Fraction(n,d)


def _as_decimal(value):
    if value is None:
        return None
    with localcontext() as ctx:
        ctx.prec=40
        return Decimal(value.numerator)/Decimal(value.denominator)


@dataclass(frozen=True)
class WatchRow:
    pair: tuple[str,str]
    state: str
    observed_at: datetime | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    midpoint: Decimal | None = None
    spread_bps: Decimal | None = None
    note: str = ""
    bid_ratio: tuple[int,int] | None = None
    ask_ratio: tuple[int,int] | None = None


@dataclass(frozen=True)
class WatchReport:
    network: str
    ledger: int
    ledger_closed_at: datetime
    rows: tuple[WatchRow,...]


def parse_book(pair, payload, observed_at):
    identity=pair_text(pair)
    if not isinstance(payload,dict) or (_asset_row(payload.get("base")),_asset_row(payload.get("counter")))!=identity:
        raise WalletOperationError("Order book market identity mismatch.")
    bid,ask=_best(payload.get("bids")),_best(payload.get("asks"))
    if bid is None and ask is None:
        return WatchRow(identity,"EMPTY",observed_at)
    ratios=dict(bid_ratio=(bid.numerator,bid.denominator) if bid is not None else None,
                ask_ratio=(ask.numerator,ask.denominator) if ask is not None else None)
    if bid is None or ask is None:
        return WatchRow(identity,"ONE_SIDED",observed_at,_as_decimal(bid),_as_decimal(ask),**ratios)
    if ask<bid:
        return WatchRow(identity,"CROSSED",observed_at,_as_decimal(bid),_as_decimal(ask),note="Crossed book; no midpoint or spread published.",**ratios)
    mid=(bid+ask)/2
    spread=(ask-bid)/mid*10000
    return WatchRow(identity,"READY",observed_at,_as_decimal(bid),_as_decimal(ask),_as_decimal(mid),_as_decimal(spread),**ratios)


def _ledger(network,getter,now):
    if network not in PASSPHRASES or _get(network,"/",getter).get("network_passphrase")!=PASSPHRASES[network]:
        raise WalletOperationError("Horizon network identity mismatch.")
    embedded=_get(network,"/ledgers",getter,{"order":"desc","limit":1}).get("_embedded")
    records=embedded.get("records") if isinstance(embedded,dict) else None
    if not isinstance(records,list) or len(records)!=1 or not isinstance(records[0],dict):
        raise WalletOperationError("Latest ledger evidence unavailable.")
    try:
        row=records[0]
        ledger=_integer(row.get("sequence"))
        closed=datetime.fromisoformat(row["closed_at"].replace("Z","+00:00"))
        if not ledger or closed.tzinfo is None or not -5<=(now()-closed).total_seconds()<=MAX_AGE_SECONDS:
            raise ValueError
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
        raise WalletOperationError("Latest ledger is stale or invalid.") from None
    return ledger,closed


def scan_watchlist(network,pairs,*,getter=None,now=None,clock=None):
    """Single bounded public sweep; no wallet keys or transaction methods."""
    getter=requests.get if getter is None else getter
    now=(lambda:datetime.now(timezone.utc)) if now is None else now
    clock=monotonic if clock is None else clock
    pairs=tuple(exact_pair(*pair_text(pair)) for pair in pairs)
    if not 1<=len(pairs)<=MAX_WATCH or len({pair_text(p) for p in pairs})!=len(pairs):
        raise WalletOperationError("Choose one to eight distinct markets.")
    deadline=clock()+SCAN_SECONDS
    ledger,closed=_ledger(network,getter,now)
    rows=[]
    for pair in pairs:
        identity=pair_text(pair)
        if clock()>=deadline or (now()-closed).total_seconds()>MAX_AGE_SECONDS:
            rows.append(WatchRow(identity,"NOT_SCANNED",note="Scan budget or ledger freshness limit reached."))
            continue
        try:
            payload=_get(network,"/order_book",getter,_params(pair))
            observed=now()
            if (observed-closed).total_seconds()>MAX_AGE_SECONDS:
                rows.append(WatchRow(identity,"UNAVAILABLE",note="Ledger freshness expired during acquisition."))
            else:
                rows.append(parse_book(pair,payload,observed))
        except WalletOperationError as exc:
            rows.append(WatchRow(identity,"UNAVAILABLE",note=str(exc)))
    return WatchReport(network,ledger,closed,tuple(rows))



@dataclass(frozen=True)
class DepthSnapshot:
    network: str
    pair: tuple[str,str]
    ledger: int
    ledger_closed_at: datetime
    observed_at: datetime
    payload: dict
    bids: tuple[tuple[Fraction,Decimal],...]
    asks: tuple[tuple[Fraction,Decimal],...]


def read_verified_depth(network,pair,*,getter=None,now=None):
    """Read the exact direct book, using validated public network/ledger evidence."""
    raw_get=requests.get if getter is None else getter
    def uncached(url,**kwargs):
        return raw_get(url,headers={"Cache-Control":"no-cache","Pragma":"no-cache"},**kwargs)
    now=(lambda:datetime.now(timezone.utc)) if now is None else now
    pair=exact_pair(*pair_text(pair))
    ledger,closed=_ledger(network,uncached,now)
    payload=_get(network,"/order_book",uncached,_params(pair,20))
    observed=now()
    try:
        if (_asset_row(payload.get("base")),_asset_row(payload.get("counter")))!=pair_text(pair):
            raise ValueError("Wrong market")
        if not -5<=(observed-closed).total_seconds()<=MAX_AGE_SECONDS:
            raise ValueError("Stale ledger")
        bids=tuple(levels(payload,"bids"))
        asks=tuple(levels(payload,"asks"))
        if any(not isinstance(row.get("price_r"),dict) for key in ("bids","asks") for row in payload[key]):
            raise ValueError("Missing exact direct book ratio")
    except (ValueError,TypeError,KeyError,InvalidOperation,ArithmeticError):
        raise WalletOperationError("Exact order-book evidence was invalid or stale.") from None
    return DepthSnapshot(network,pair_text(pair),ledger,closed,observed,payload,bids,asks)


def read_depth_with_fallback(network,pair,sdk_read,*,getter=None):
    """Prefer a complete exact SDK book, otherwise try the same direct REST book.

    Do not invent a side from candles, invert unrelated markets, or combine snapshots.
    A valid one-sided book remains an observation, not permission to trade either side.
    """
    primary=None
    try:
        candidate=sdk_read()
        if not isinstance(candidate,dict) or (_asset_row(candidate.get("base")),_asset_row(candidate.get("counter")))!=pair_text(pair):
            raise WalletOperationError("Wrong SDK market.")
        bids,asks=levels(candidate,"bids"),levels(candidate,"asks")
        primary=(candidate,"SDK order book",datetime.now(timezone.utc),len(bids)+len(asks))
        if bids and asks:
            return primary[:3]
    except Exception:
        pass
    try:
        depth=read_verified_depth(network,pair,getter=getter)
        return depth.payload,"Verified direct order book",depth.observed_at
    except WalletOperationError:
        if primary is None or not primary[3]:
            raise
    if primary is None:
        raise WalletOperationError("Order book unavailable.")
    if (datetime.now(timezone.utc)-primary[2]).total_seconds()>MAX_AGE_SECONDS:
        raise WalletOperationError("SDK book observation expired during fallback.")
    return primary[0],"SDK partial order book · direct fallback unavailable",primary[2]
