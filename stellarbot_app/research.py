"""Deterministic, offline funded-spot research. No network or signing authority."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from decimal import Decimal, Context, ROUND_DOWN, ROUND_UP, localcontext
import hashlib
import json
import re
import stat
from pathlib import Path

from stellarbot_app.public_account import valid_account, HORIZON

D = Decimal
ZERO = D("0")
UNIT = D("0.0000001")
MAX_BYTES = 16 * 1024 * 1024
MAX_CANDLES = 50000
STRATEGY = "stellarbot-macd-rsi-v1"
NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,12})?\Z")


class ResearchError(ValueError):
    """Safe, actionable failure before simulation."""


class ResearchCancelled(ResearchError):
    """A cooperative cancellation; discard partial results."""

def _check_cancel(cancelled):
    if cancelled is not None and cancelled():
        raise ResearchCancelled("Research cancelled.")


def _number(value, name, *, positive=False, places=12):
    if not isinstance(value, str) or not NUMBER.fullmatch(value):
        raise ResearchError(f"{name} must be a bounded non-negative decimal string.")
    result = D(value)
    if (positive and result <= ZERO) or result.as_tuple().exponent < -places:
        raise ResearchError(f"Invalid {name} precision or value.")
    return result


def _asset(value):
    if not isinstance(value, dict) or set(value) != {"code", "issuer"}:
        raise ResearchError("Explicit asset code and issuer are required.")
    code, issuer = value["code"], value["issuer"]
    if code == "XLM" and issuer is None:
        return ("XLM", None)
    if (not isinstance(code, str) or not 1 <= len(code) <= 12
            or not code.isascii() or not code.isalnum() or not valid_account(issuer)):
        raise ResearchError("Invalid issuer-qualified Stellar asset.")
    return code, issuer


@dataclass(frozen=True)
class Candle:
    open_time: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class Dataset:
    network: str
    base: tuple
    quote: tuple
    interval_seconds: int
    source: str
    candles: tuple[Candle, ...]
    sha256: str
    as_of: int


def read_dataset(path, *, cancelled=None):
    # Only read a bounded local regular file, checking cancellation between chunks.
    _check_cancel(cancelled)
    try:
        path = Path(path)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ResearchError("Select a regular local dataset file.")
        chunks, total = [], 0
        with path.open("rb") as file:
            while True:
                _check_cancel(cancelled)
                chunk = file.read(min(65536, MAX_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ResearchError("Dataset exceeds the 16 MiB limit.")
    except (OSError, TypeError, ValueError) as exc:
        if isinstance(exc, ResearchError):
            raise
        raise ResearchError("Cannot read the local dataset.") from None
    return b"".join(chunks)

def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ResearchError("Duplicate JSON fields are not allowed.")
        result[key] = value
    return result


def parse_dataset(raw, as_of, *, cancelled=None):
    _check_cancel(cancelled)
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ResearchError("Dataset must be bounded JSON bytes.")
    if type(as_of) is not int or not 0 < as_of <= 253402300799:
        raise ResearchError("As-of must be a positive Unix timestamp in seconds.")
    if as_of > int(datetime.now(timezone.utc).timestamp()):
        raise ResearchError("As-of cannot be in the future.")
    try:
        data = json.loads(raw, object_pairs_hook=_unique_json)
    except (UnicodeError, ValueError, RecursionError):
        raise ResearchError("Invalid dataset JSON.") from None
    if not isinstance(data, dict) or set(data) != {
        "network", "base", "quote", "interval_seconds", "source", "candles"
    }:
        raise ResearchError("Dataset must contain network, base, quote, interval, source and candles.")
    network, interval, source = data["network"], data["interval_seconds"], data["source"]
    if not isinstance(network, str) or network not in HORIZON:
        raise ResearchError("Unknown Stellar network.")
    if type(interval) is not int or interval not in {60, 300, 900, 3600, 14400, 86400}:
        raise ResearchError("Unsupported candle interval in seconds.")
    if not isinstance(source, str) or not source.strip() or len(source) > 200:
        raise ResearchError("Dataset provenance label is required (max 200 characters).")
    base, quote = _asset(data["base"]), _asset(data["quote"])
    if base == quote:
        raise ResearchError("Base and quote assets must differ.")
    rows = data["candles"]
    if not isinstance(rows, list) or not 35 <= len(rows) <= MAX_CANDLES:
        raise ResearchError("Dataset requires 35 to 50,000 completed candles.")
    previous = None
    candles = []
    for index, row in enumerate(rows):
        if index % 128 == 0:
            _check_cancel(cancelled)
        if not isinstance(row, dict) or set(row) != {"open_time", "open", "high", "low", "close", "volume"}:
            raise ResearchError("Each candle requires open_time, OHLC and base volume.")
        start = row["open_time"]
        if (type(start) is not int or start < 0 or start % interval
                or start + interval > as_of):
            raise ResearchError("Unaligned or unfinished candle; check the as-of timestamp.")
        if previous is not None and start != previous + interval:
            raise ResearchError("Missing, duplicate or out-of-order candles.")
        opening, high, low, close = (_number(row[key], key, positive=True)
                                     for key in ("open", "high", "low", "close"))
        volume = _number(row["volume"], "base volume", places=7)
        if low > min(opening, close) or high < max(opening, close):
            raise ResearchError("Inconsistent OHLC prices.")
        candles.append(Candle(start, opening, high, low, close, volume))
        previous = start
    return Dataset(network, base, quote, interval, source, tuple(candles),
                   hashlib.sha256(raw).hexdigest(), as_of)


@dataclass(frozen=True)
class ResearchConfig:
    initial_cash: str = "100"
    fee_bps: str = "30"
    slippage_bps: str = "20"
    max_exposure: str = "0.25"
    drawdown_limit: str = "0.10"
    volume_participation: str = "0.01"

    def values(self):
        cash = _number(self.initial_cash, "initial cash", positive=True, places=7)
        fee = _number(self.fee_bps, "fee bps", places=4) / D("10000")
        slip = _number(self.slippage_bps, "slippage bps", places=4) / D("10000")
        exposure = _number(self.max_exposure, "max exposure", positive=True, places=7)
        drawdown = _number(self.drawdown_limit, "drawdown limit", positive=True, places=7)
        participation = _number(self.volume_participation, "volume participation", positive=True, places=7)
        if fee > D("0.1") or slip > D("0.1") or any(v > 1 for v in (exposure, drawdown, participation)):
            raise ResearchError("Fee/slippage must be <= 1,000 bps; risk limits must be <= 1.")
        return cash, fee, slip, exposure, drawdown, participation


class MacdRsi:
    """Versioned evolution of the old MACD + RSI strategy, using only past closes.

    EMA starts at the first close, exposed after 12/26 observations. MACD
    signal starts at the first mature MACD, exposed after 9 observations.
    RSI uses Wilder's initial 14 changes then recursive smoothing.
    """
    def __init__(self):
        self.count = 0
        self.previous = self.fast = self.slow = self.signal_ema = None
        self.macd_count = 0
        self.gain = self.loss = ZERO

    @staticmethod
    def ema(prior, value, period):
        return value if prior is None else prior + (value - prior) * D(2) / D(period + 1)

    def observe(self, close):
        self.count += 1
        self.fast = self.ema(self.fast, close, 12)
        self.slow = self.ema(self.slow, close, 26)
        if self.previous is not None:
            delta = close - self.previous
            gain, loss = max(delta, ZERO), max(-delta, ZERO)
            if self.count <= 15:
                self.gain += gain / D(14)
                self.loss += loss / D(14)
            else:
                self.gain = (self.gain * 13 + gain) / 14
                self.loss = (self.loss * 13 + loss) / 14
        self.previous = close
        if self.count < 26:
            return None
        macd = self.fast - self.slow
        self.macd_count += 1
        self.signal_ema = self.ema(self.signal_ema, macd, 9)
        if self.macd_count < 9:
            return None
        if self.gain == ZERO and self.loss == ZERO:
            rsi = D("50")
        elif self.loss == ZERO:
            rsi = D("100")
        else:
            rsi = D(100) - D(100) / (1 + self.gain / self.loss)
        if macd > self.signal_ema and rsi < 30:
            return "BUY"
        if macd < self.signal_ema and rsi > 70:
            return "SELL"
        return None


def _floor(value):
    return value.quantize(UNIT, rounding=ROUND_DOWN)


def _ceil(value):
    return value.quantize(UNIT, rounding=ROUND_UP)


def _text(value):
    return format(value, "f")


def _simulate(dataset, config, strategy, *, cancelled=None):
    initial, fee_rate, slip, exposure, drawdown_limit, participation = config.values()
    cash, position, fees, peak, max_drawdown = initial, ZERO, ZERO, initial, ZERO
    pending = None
    stopped = False
    fills, curve, risk_events = [], [], []
    signals, blocked = 0, 0
    for i, candle in enumerate(dataset.candles):
        if i % 128 == 0:
            _check_cancel(cancelled)
        if pending is not None:
            side, signal_time = pending
            pending = None
            # The volume ceiling is based on the already closed prior candle.
            # The execution candle's full volume is never used at its open.
            cap = _floor(dataset.candles[i - 1].volume * participation)
            price = candle.open * (1 + slip if side == "BUY" else 1 - slip)
            if side == "BUY" and not stopped and position == ZERO:
                budget = _floor(cash * exposure)
                quantity = min(cap, _floor(budget / (price * (1 + fee_rate))))
                gross = _ceil(quantity * price)
                fee = _ceil(gross * fee_rate)
                # Round conservatively and refuse a fill if quantization breaches limits.
                if quantity > ZERO and gross > ZERO and gross + fee <= budget:
                    cash -= gross + fee
                    position += quantity
                else:
                    quantity = ZERO
            elif side == "SELL" and position > ZERO:
                quantity = min(position, cap)
                gross = _floor(quantity * price)
                fee = _ceil(gross * fee_rate)
                if quantity > ZERO and gross > fee:
                    position -= quantity
                    cash += gross - fee
                else:
                    quantity = ZERO
            else:
                quantity = ZERO
            if quantity > ZERO:
                fees += fee
                fills.append({"side": side, "signal_at": signal_time, "filled_at": candle.open_time,
                              "quantity": _text(quantity), "price": _text(price),
                              "quote_fee": _text(fee), "quote_cash": _text(cash),
                              "base_position": _text(position), "status": "simulated_fill"})
            else:
                blocked += 1
        equity = _floor(cash + position * candle.close)
        peak = max(peak, equity)
        dd = (peak - equity) / peak
        max_drawdown = max(max_drawdown, dd)
        at = candle.open_time + dataset.interval_seconds
        curve.append({"at": at, "equity_quote": _text(equity), "drawdown": _text(dd),
                      "quote_cash": _text(cash), "base_position": _text(position)})
        if not stopped and dd >= drawdown_limit:
            stopped = True
            risk_events.append({"at": at, "code": "drawdown_circuit_breaker", "drawdown": _text(dd)})
        if stopped:
            if position > ZERO:
                pending = ("SELL", at)
        else:
            side = strategy.observe(candle.close)
            if side is not None:
                signals += 1
                if (side == "BUY" and position == ZERO) or (side == "SELL" and position > ZERO):
                    pending = (side, at)
                else:
                    blocked += 1
    ending_equity = D(curve[-1]["equity_quote"])
    return {
        "status": "simulated_activity" if fills else "no_trades",
        "signal_count": signals, "simulated_fill_count": len(fills),
        "blocked_signal_or_fill_count": blocked,
        "unfilled_final_intent": pending[0] if pending else None,
        "circuit_breaker_triggered": stopped,
        "initial_quote_cash": _text(initial), "ending_quote_cash": _text(cash),
        "ending_base_position": _text(position), "ending_equity_quote": _text(ending_equity),
        "return_fraction": _text((ending_equity - initial) / initial),
        "max_drawdown_fraction": _text(max_drawdown), "transaction_cost_quote": _text(fees),
        "fills": fills, "equity_curve": curve, "risk_events": risk_events,
    }


def run_research(raw, as_of, config=None, *, cancelled=None):
    """Return deterministic report for the exact supplied data and configuration."""
    config = config or ResearchConfig()
    if not isinstance(config, ResearchConfig):
        raise ResearchError("Invalid research configuration.")
    # Local decimal context avoids caller-dependent precision and rounding.
    with localcontext(Context(prec=48)):
        dataset = parse_dataset(raw, as_of, cancelled=cancelled)
        settings = asdict(config)
        config_hash = hashlib.sha256(json.dumps(
            {"strategy": STRATEGY, "config": settings, "as_of": as_of},
            sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()
        report = _simulate(dataset, config, MacdRsi(), cancelled=cancelled)
        _check_cancel(cancelled)
        return {
            "mode": "offline_paper_research", "strategy": STRATEGY,
            "dataset_sha256": dataset.sha256, "configuration_sha256": config_hash,
            "source": dataset.source, "source_verification": "user_supplied_unverified",
            "network": dataset.network, "base": {"code": dataset.base[0], "issuer": dataset.base[1]},
            "quote": {"code": dataset.quote[0], "issuer": dataset.quote[1]},
            "interval_seconds": dataset.interval_seconds, "candle_count": len(dataset.candles),
            "first_open_time": dataset.candles[0].open_time,
            "last_close_time": dataset.candles[-1].open_time + dataset.interval_seconds,
            "as_of": as_of, "config": settings,
            "limitations": ["Hypothetical next-open fills; not live orders or settlement.",
                            "Prior-candle participation is only a liquidity proxy.",
                            "No trustline/reserve/fee-network execution authorization is implied.",
                            "Open ending positions marked at last completed close; not liquidated automatically."],
            **report,
        }
