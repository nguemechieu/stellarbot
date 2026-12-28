"""Read-only Stellar market analysis using the existing verified candle pipeline."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D, Context, localcontext
from urllib.parse import parse_qs, urlsplit
import re

import requests

from stellarbot_app.market_data import (
    HORIZON, RESOLUTIONS, MarketDataError, _HorizonReader, _pair_params,
    _records, _timestamp, acquire_history, asset_argument,
)
from stellarbot_app.research import MacdRsi, ResearchError, _number, parse_dataset

VERSION = "stellar-market-analysis-v1"
CANDLE_COUNT = 100
TRADE_LIMIT = 100
MAX_LEDGER_AGE = 120


@dataclass(frozen=True)
class Pivot:
    kind: str
    price: D
    candle_open: int
    confirmed_at: int


@dataclass(frozen=True)
class TechnicalReport:
    network: str
    base: tuple
    quote: tuple
    interval: int
    dataset_sha256: str
    source: str
    close_at: int
    close: D
    indicators: tuple
    pivots: tuple[Pivot, ...]
    structure: str


def technical_analysis(raw, as_of, *, cancelled=None):
    """Only completed contiguous data; confirmed 2-left/2-right strict pivots."""
    dataset = parse_dataset(raw, as_of, cancelled=cancelled)
    candles = dataset.candles
    period = dataset.interval_seconds
    model = MacdRsi()
    with localcontext(Context(prec=48)):
        atr = D(0)
        pivots = []
        for i, candle in enumerate(candles):
            if cancelled and cancelled():
                raise MarketDataError("Market analysis cancelled.")
            model.observe(candle.close)
            tr = candle.high-candle.low
            if i:
                previous = candles[i-1].close
                tr = max(tr, abs(candle.high-previous), abs(candle.low-previous))
            atr = atr + tr / 14 if i < 14 else (atr * 13 + tr) / 14
            if i >= 4:
                center = candles[i-2]
                around = candles[i-4:i-2] + candles[i-1:i+1]
                for kind, price, valid in (
                    ("High", center.high, all(center.high > c.high for c in around)),
                    ("Low", center.low, all(center.low < c.low for c in around)),
                ):
                    if valid:
                        pivots.append(Pivot(kind, price, center.open_time, candle.open_time+period))
        rsi = (D(50) if model.gain == model.loss == 0 else D(100) if model.loss == 0
               else D(100)-D(100)/(1+model.gain/model.loss))
        close = candles[-1].close
        sma = sum(c.close for c in candles[-20:])/20
        std = (sum((c.close-sma)**2 for c in candles[-20:])/20).sqrt()
        avg_volume = sum(c.volume for c in candles[-21:-1])/20
        macd = model.fast-model.slow
        indicators = (
            ("SMA 20", sma), ("EMA 12", model.fast), ("EMA 26", model.slow),
            ("RSI 14 (Wilder)", rsi), ("MACD 12/26", macd),
            ("MACD signal 9", model.signal_ema), ("MACD histogram", macd-model.signal_ema),
            ("ATR 14 (Wilder)", atr), ("ATR / close (%)", atr/close*100),
            ("Bollinger upper (20, 2σ)", sma+2*std),
            ("Bollinger lower (20, 2σ)", sma-2*std),
            ("Last candle base volume", candles[-1].volume),
            ("Base volume / prior 20 average", candles[-1].volume/avg_volume if avg_volume else None),
        )
        highs = [p for p in pivots if p.kind == "High"]
        lows = [p for p in pivots if p.kind == "Low"]
        structure = "Insufficient confirmed swing evidence"
        if len(highs) >= 2 and len(lows) >= 2:
            h, l = highs[-1].price-highs[-2].price, lows[-1].price-lows[-2].price
            structure = ("Higher highs / higher lows" if h > 0 and l > 0 else
                         "Lower highs / lower lows" if h < 0 and l < 0 else "Mixed / range")
        indicators += (("Latest confirmed swing high", highs[-1].price if highs else None),
                       ("Latest confirmed swing low", lows[-1].price if lows else None))
        return TechnicalReport(dataset.network, dataset.base, dataset.quote, period,
                               dataset.sha256, dataset.source, candles[-1].open_time+period,
                               close, indicators, tuple(pivots), structure)


@dataclass(frozen=True)
class TradePrint:
    trade_id: str
    closed_at: int
    base_amount: D
    quote_amount: D
    observed_price: D
    provider_side: str


@dataclass(frozen=True)
class TradeSample:
    network: str
    base: tuple
    quote: tuple
    observed_at: int
    ledger: int
    ledger_closed_at: int
    trades: tuple[TradePrint, ...]
    base_seller_volume: D
    counter_seller_volume: D
    unclassified_volume: D
    response_sha256: str


def _exact_scope(body, host, params):
    try:
        url = urlsplit(body["_links"]["self"]["href"])
        query = parse_qs(url.query, keep_blank_values=True, max_num_fields=30)
    except (KeyError, ValueError, TypeError, AttributeError):
        raise MarketDataError("Recent trade scope could not be verified.") from None
    if (url.scheme, url.netloc, url.path, url.fragment) != ("https", urlsplit(host).netloc, "/trades", ""):
        raise MarketDataError("Recent trade endpoint mismatch.")
    if (any(query.get(k) != [str(v)] for k, v in params.items()) or
            any(k in query and k not in params for k in (
                "base_asset_code","base_asset_issuer","counter_asset_code",
                "counter_asset_issuer","offer_id","trade_type")) or
            query.get("cursor",[""]) != [""]):
        raise MarketDataError("Recent trade market scope mismatch.")


def _trade_id(row):
    value = row.get("id")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,10}", value):
        raise MarketDataError("Invalid recent trade identifier.")
    return value


def recent_trades(network, base, quote, *, limit=TRADE_LIMIT, getter=None, cancelled=None,
                  now=None):
    """Bounded recent sample, NOT all-market flow, aggressor classification or depth."""
    if network not in HORIZON or type(limit) is not int or not 1 <= limit <= TRADE_LIMIT:
        raise MarketDataError("Unsupported network or trade sample size.")
    base_id, quote_id = asset_argument(base), asset_argument(quote)
    base_id, quote_id = (base_id["code"],base_id["issuer"]), (quote_id["code"],quote_id["issuer"])
    if base_id == quote_id:
        raise MarketDataError("Choose two different exact assets.")
    now = now or (lambda: int(datetime.now(timezone.utc).timestamp()))
    pair = _pair_params(base_id,quote_id)
    params = {**pair, "limit":limit, "order":"desc"}
    session = requests.Session() if getter is None else None
    if session is not None:
        # Read current public ledger metadata rather than intermediary cache.
        session.headers.update({"Cache-Control":"no-cache","Pragma":"no-cache"})
    reader = _HorizonReader(network, getter or session.get, cancelled)
    try:
        before = reader.bounds()["latest"]
        if not -5 <= now()-before["closed_at"] <= MAX_LEDGER_AGE:
            raise MarketDataError("Horizon ledger is stale.")
        body = reader.read("/trades", params)
        response_hash = reader.responses[-1]["response_sha256"]
        _exact_scope(body,reader.host,params)
        after = reader.bounds()["latest"]
        observed = now()
        if (after["sequence"] < before["sequence"] or after["closed_at"] < before["closed_at"]
                or not -5 <= observed-after["closed_at"] <= MAX_LEDGER_AGE):
            raise MarketDataError("Invalid or stale ledger during recent trade query.")
        rows = _records(body)
        if len(rows) > limit:
            raise MarketDataError("Recent trade sample exceeded requested limit.")
        # A trade endpoint replica may be one ledger ahead of the root
        # metadata. Refresh the independently verified ledger bound once.
        # Duplicate/out-of-order/future rows still fail below.
        if rows and isinstance(rows[0],dict):
            newest=_timestamp(rows[0].get("ledger_close_time"))
            if newest>after["closed_at"] and newest<=observed+5:
                refreshed=reader.bounds()["latest"]
                observed=now()
                if (refreshed["sequence"]<after["sequence"] or refreshed["closed_at"]<after["closed_at"]
                        or not -5<=observed-refreshed["closed_at"]<=MAX_LEDGER_AGE
                        or newest>refreshed["closed_at"]):
                    raise MarketDataError("Recent trade ledger evidence has not caught up.")
                after=refreshed
        seen, prints = set(), []
        previous = after["closed_at"]
        with localcontext(Context(prec=48)):
            volumes = {"Base seller":D(0), "Counter seller":D(0), "Unclassified":D(0)}
            for row in rows:
                if not isinstance(row,dict) or any(row.get(k)!=v for k,v in pair.items()):
                    raise MarketDataError("Recent trade asset identity mismatch.")
                for prefix, identity in (("base",base_id),("counter",quote_id)):
                    if identity[1] is None and (row.get(prefix+"_asset_issuer") or row.get(prefix+"_asset_code")):
                        raise MarketDataError("Unexpected native asset identity fields.")
                identity = _trade_id(row)
                closed = _timestamp(row.get("ledger_close_time"))
                if identity in seen or closed > previous or closed > observed+5:
                    raise MarketDataError("Duplicate or out-of-order recent trade.")
                seen.add(identity)
                previous = closed
                ba, qa = (_number(row.get(key),key,positive=True,places=7)
                          for key in ("base_amount","counter_amount"))
                side = row.get("base_is_seller")
                side = "Base seller" if side is True else "Counter seller" if side is False else "Unclassified"
                volumes[side] += ba
                prints.append(TradePrint(identity,closed,ba,qa,qa/ba,side))
        return TradeSample(network,base_id,quote_id,observed,after["sequence"],after["closed_at"],
                           tuple(prints),volumes["Base seller"],volumes["Counter seller"],
                           volumes["Unclassified"],response_hash)
    finally:
        if session is not None:
            session.close()


def acquire_technical(network, base, quote, interval, *, cancelled=None, reader=acquire_history):
    if type(interval) is not int or interval not in RESOLUTIONS:
        raise MarketDataError("Unsupported timeframe.")
    # Allow Horizon time to ingest the final complete bucket. Do not include
    # the bucket ending at the current aligned boundary if it just closed.
    end = (int(datetime.now(timezone.utc).timestamp())-MAX_LEDGER_AGE)//interval*interval
    result = reader(network,asset_argument(base),asset_argument(quote),interval,
                    end-CANDLE_COUNT*interval,end,cancelled=cancelled)
    if result.dataset is None:
        raise MarketDataError(result.receipt.get("reason","Verified history unavailable."))
    analysis = technical_analysis(result.dataset,end,cancelled=cancelled)
    base_id, quote_id = asset_argument(base), asset_argument(quote)
    if (analysis.network != network or analysis.base != (base_id["code"],base_id["issuer"])
            or analysis.quote != (quote_id["code"],quote_id["issuer"]) or analysis.interval != interval
            or analysis.close_at != end or result.receipt.get("dataset_sha256") != analysis.dataset_sha256):
        raise MarketDataError("Verified candle analysis source scope mismatch.")
    return analysis
