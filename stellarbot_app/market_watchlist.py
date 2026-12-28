"""Read-only exact-market discovery and bounded Stellar SDEX watchlist."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import json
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


def _params(pair):
    result={"limit":1}
    for prefix,value in zip(("selling_","buying_"),pair):
        kind="native" if value.is_native() else "credit_alphanum4" if len(value.code)<=4 else "credit_alphanum12"
        result[prefix+"asset_type"]=kind
        if not value.is_native():
            result[prefix+"asset_code"]=value.code
            result[prefix+"asset_issuer"]=value.issuer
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
    if bid is None or ask is None:
        return WatchRow(identity,"ONE_SIDED",observed_at,_as_decimal(bid),_as_decimal(ask))
    if ask<bid:
        return WatchRow(identity,"CROSSED",observed_at,_as_decimal(bid),_as_decimal(ask),note="Crossed book; no midpoint or spread published.")
    mid=(bid+ask)/2
    spread=(ask-bid)/mid*10000
    return WatchRow(identity,"READY",observed_at,_as_decimal(bid),_as_decimal(ask),_as_decimal(mid),_as_decimal(spread))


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

