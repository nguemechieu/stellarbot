"""Read-only Stellar order-book streaming and local threshold alerts."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from time import monotonic

import requests

from stellarbot_app.market_watchlist import (
    MAX_AGE_SECONDS, WatchReport, exact_pair, pair_text, parse_book, _ledger, _params,
)
from stellarbot_app.public_account import HORIZON
from stellarbot_app.wallet_operations import WalletOperationError

MAX_ALERTS = 32
MAX_EVENT_BYTES = 65536
MAX_SESSION_BYTES = 2_000_000
MAX_ATTEMPTS = 3
STREAM_SECONDS = 45


@dataclass(frozen=True)
class AlertRule:
    pair: tuple[str, str]
    metric: str
    condition: str
    threshold: Decimal


def make_rule(pair, metric, condition, threshold):
    identity = pair_text(exact_pair(*pair))
    if metric not in ("midpoint", "spread_bps") or condition not in ("above", "below"):
        raise ValueError("Choose a supported metric and direction.")
    if not isinstance(threshold, str) or not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,18})?", threshold):
        raise ValueError("Enter a nonnegative decimal threshold (up to 18 decimal places).")
    value = Decimal(threshold)
    if metric == "midpoint" and value <= 0:
        raise ValueError("Price threshold must be positive.")
    return AlertRule(identity, metric, condition, value)


def load_rules(raw):
    if raw is None:
        return []
    try:
        if not isinstance(raw, str) or len(raw) > 16000:
            raise ValueError
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > MAX_ALERTS:
            raise ValueError
        result = []
        for row in rows:
            if not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], list) or len(row[0]) != 2:
                raise ValueError
            rule = make_rule(*row)
            if rule not in result:
                result.append(rule)
        return result
    except (ValueError, TypeError, InvalidOperation):
        return []


def dump_rules(rules):
    return json.dumps([[r.pair, r.metric, r.condition, format(r.threshold, "f")] for r in rules])


class AlertMonitor:
    """No execution authority. First fresh observation establishes a baseline."""
    def __init__(self, network, rules=()):
        self.network = network
        self.rules = list(rules)
        self.last = {}

    def clear(self):
        self.last.clear()

    def observe(self, report, now=None):
        now = now or datetime.now(timezone.utc)
        if report is None or report.network != self.network or not -5 <= (now-report.ledger_closed_at).total_seconds() <= MAX_AGE_SECONDS:
            self.clear()
            return []
        rows = {row.pair: row for row in report.rows}
        results = []
        for rule in self.rules:
            row = rows.get(rule.pair)
            if row is None:
                continue  # selected-pair streams do not observe other markets
            value = getattr(row, rule.metric)
            if (row.state != "READY" or row.observed_at is None or
                    not -5 <= (now-row.observed_at).total_seconds() <= MAX_AGE_SECONDS or
                    not isinstance(value, Decimal) or not value.is_finite()):
                self.last.pop(rule, None)
                continue
            old = self.last.get(rule)
            if old and row.observed_at <= old[0]:
                continue
            reached = value >= rule.threshold if rule.condition == "above" else value <= rule.threshold
            self.last[rule] = (row.observed_at, reached)
            if old and (row.observed_at-old[0]).total_seconds() <= MAX_AGE_SECONDS and reached and not old[1]:
                results.append((rule, value, row.observed_at))
        return results


def event_payloads(chunks, cancelled, deadline, clock=monotonic):
    """Bounded SSE parser with multiline data and heartbeat support."""
    buffer = bytearray()
    data = []
    data_size = total = 0
    event_name = b""
    for chunk in chunks:
        if cancelled.is_set() or clock() >= deadline:
            return
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_SESSION_BYTES:
            raise WalletOperationError("Stream byte budget exceeded.")
        buffer.extend(chunk)
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer = bytearray(rest)
            line = line.rstrip(b"\r")
            if len(line) > MAX_EVENT_BYTES:
                raise WalletOperationError("Stream line too large.")
            if not line:
                if data and event_name != b"open":
                    try:
                        payload = json.loads(b"\n".join(data).decode("utf-8"))
                    except (ValueError, UnicodeError):
                        raise WalletOperationError("Invalid market stream payload.") from None
                    yield payload
                data = []
                data_size = 0
                event_name = b""
            elif line.startswith(b"data:"):
                value = line[5:].removeprefix(b" ")
                data_size += len(value) + 1
                if data_size > MAX_EVENT_BYTES:
                    raise WalletOperationError("Stream event too large.")
                data.append(value)
            elif line.startswith(b"event:"):
                event_name = line[6:].strip()
                if event_name == b"error":
                    raise WalletOperationError("Provider reported a stream error.")
            if cancelled.is_set() or clock() >= deadline:
                return
        if len(buffer) > MAX_EVENT_BYTES:
            raise WalletOperationError("Stream line too large.")


def stream_market(network, pair, publish, cancelled, *, getter=None, now=None, clock=None):
    """One exact pair, up to three bounded HTTPS/SSE attempts; no credentials.

    Returns a sanitized outcome. Each reconnect rechecks the public chain identity
    and ledger. An observation uses the connection's verification ledger, not a
    claimed per-event ledger. The caller owns cancellation and refresh fallback.
    """
    getter = requests.get if getter is None else getter
    now = (lambda: datetime.now(timezone.utc)) if now is None else now
    clock = monotonic if clock is None else clock
    pair = exact_pair(*pair_text(pair))
    if network not in HORIZON:
        raise WalletOperationError("Unsupported network.")
    for attempt in range(MAX_ATTEMPTS):
        if cancelled.is_set():
            return "Stream stopped."
        try:
            ledger, closed = _ledger(network, getter, now)
            if cancelled.is_set():
                return "Stream stopped."
            deadline = clock() + STREAM_SECONDS
            with getter(HORIZON[network]+"/order_book", params=_params(pair), headers={"Accept": "text/event-stream"},
                        timeout=(5, 8), allow_redirects=False, stream=True) as response:
                if response.status_code != 200 or response.headers.get("Content-Type", "").split(";")[0].strip().lower() != "text/event-stream":
                    raise WalletOperationError("Provider did not establish an order-book event stream.")
                last = None
                for payload in event_payloads(response.iter_content(256), cancelled, deadline, clock):
                    observed = now()
                    if not -5 <= (observed-closed).total_seconds() <= MAX_AGE_SECONDS:
                        raise WalletOperationError("Stream verification ledger expired.")
                    row = parse_book(pair, payload, observed)
                    # Stream events can be bursts: bound queued GUI observations.
                    if last is None or clock()-last >= 1:
                        publish(WatchReport(network, ledger, closed, (row,)))
                        last = clock()
                if cancelled.is_set():
                    return "Stream stopped."
        except (WalletOperationError, requests.RequestException, ValueError, OSError, TypeError):
            pass
        if attempt+1 < MAX_ATTEMPTS and cancelled.wait(2**attempt):
            return "Stream stopped."
    return "Stream unavailable or observation window ended. Use Refresh or enable 60-second polling."
