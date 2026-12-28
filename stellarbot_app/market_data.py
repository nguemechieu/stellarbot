"""Bounded public Horizon acquisition with a coverage receipt, never execution."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext, Context
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import requests
from stellar_sdk import Network

from stellarbot_app.public_account import HORIZON
from stellarbot_app.research import ResearchError, _asset, _number, parse_dataset

MAX_PROVIDER_CANDLES = 5000
PAGE_BUCKETS = 200
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ACQUISITION_SECONDS = 120
NATIVE_RESOLUTIONS = {60, 300, 900, 3600, 86400}
RESOLUTIONS = NATIVE_RESOLUTIONS | {14400}
PASSPHRASES = {"mainnet": Network.PUBLIC_NETWORK_PASSPHRASE,
               "testnet": Network.TESTNET_NETWORK_PASSPHRASE}


class MarketDataError(ResearchError):
    """A sanitized provider or coverage failure."""


@dataclass(frozen=True)
class CoverageResult:
    dataset: bytes | None
    receipt: dict


def asset_argument(value):
    if value == "XLM":
        return {"code": "XLM", "issuer": None}
    if not isinstance(value, str) or value.count(":") != 1:
        raise MarketDataError("Use native XLM or an issued CODE:PUBLIC_ISSUER.")
    code, issuer = value.split(":")
    asset = {"code": code, "issuer": issuer}
    _asset(asset)
    return asset


def _integer(value, name):
    if isinstance(value, str) and 0 < len(value) <= 16 and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value < 0:
        raise MarketDataError(f"Invalid Horizon {name}.")
    return value


def _timestamp(value):
    try:
        if not isinstance(value, str) or not value.endswith("Z"):
            raise ValueError
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        if parsed.microsecond:
            raise ValueError
        return int(parsed.timestamp())
    except (TypeError, ValueError, OverflowError, OSError):
        raise MarketDataError("Invalid ledger close timestamp.") from None


def _records(body):
    records = body.get("_embedded", {}).get("records") if isinstance(body, dict) and isinstance(body.get("_embedded"), dict) else None
    if not isinstance(records, list):
        raise MarketDataError("Horizon response lacks a records collection.")
    return records


def _check_budget(started, cancelled):
    if cancelled is not None and cancelled():
        raise MarketDataError("Market data acquisition cancelled.")
    if monotonic() - started > MAX_ACQUISITION_SECONDS:
        raise MarketDataError("Market data acquisition time limit exceeded.")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MarketDataError("Duplicate fields in Horizon response.")
        result[key] = value
    return result


# Public Horizon requests are not authenticated account or signing APIs. Refuse
# an unexpected credential-bearing response rather than fingerprinting it.
_PRIVATE_FIELDS=frozenset({"password","passwd","secret","secret_key","private_key",
    "seed","seed_phrase","mnemonic","access_token","refresh_token","api_key",
    "authorization","session_token","client_secret","credentials"})


def _reject_private_fields(body, *, identity=False):
    stack=[body]
    while stack:
        node=stack.pop()
        if isinstance(node,dict):
            for key,value in node.items():
                normalized=key.casefold().replace("-","_")
                if normalized in _PRIVATE_FIELDS or (normalized=="network_passphrase" and not identity):
                    raise MarketDataError("Unexpected credential-like data in public Horizon response.")
                stack.append(value)
        elif isinstance(node,list):
            stack.extend(node)


class _HorizonReader:
    def __init__(self, network, getter, cancelled):
        self.host = HORIZON[network]
        self.network = network
        self.getter = getter
        self.cancelled = cancelled
        self.started = monotonic()
        self.responses = []

    def read(self, path, params=None):
        # Never use this evidence reader for arbitrary URLs or account secrets.
        if path not in ("/","/trades","/trade_aggregations") and not re.fullmatch(r"/ledgers/[1-9][0-9]{0,15}",path):
            raise MarketDataError("Unsupported public market-data endpoint.")
        _check_budget(self.started, self.cancelled)
        try:
            with self.getter(self.host + path, params=params or {}, timeout=(8, 12),
                             allow_redirects=False, stream=True) as response:
                status = response.status_code
                if status != 200:
                    self.responses.append({"path": path, "params": params or {}, "http_status": status})
                    if status == 429:
                        raise MarketDataError("Horizon rate limit reached; try a smaller request later.")
                    raise MarketDataError(f"Horizon request unavailable (HTTP {status}).")
                chunks, size = [], 0
                for chunk in response.iter_content(chunk_size=65536):
                    _check_budget(self.started, self.cancelled)
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise MarketDataError("Horizon response exceeded the size limit.")
                    chunks.append(chunk)
                payload = b"".join(chunks)
                result = json.loads(payload, object_pairs_hook=_unique)
                if not isinstance(result, dict):
                    raise MarketDataError("Invalid Horizon response.")
                _reject_private_fields(result,identity=path=="/")
                metadata={"path":path,"params":params or {},"http_status":status,"response_bytes":size}
                if path=="/":
                    # The public Stellar network identifier is not a password.
                    # Validate it by equality and retain only the outcome;
                    # never hash this identity/metadata response.
                    if result.get("network_passphrase")!=PASSPHRASES[self.network]:
                        raise MarketDataError("Horizon network identity mismatch.")
                    metadata["network_identity_verified"]=True
                else:
                    # SHA-256 identifies exact bytes of public market/ledger
                    # evidence. It is not password hashing or authentication.
                    metadata["response_sha256"]=hashlib.sha256(payload).hexdigest()
                self.responses.append(metadata)
                return result
        except MarketDataError:
            raise
        except (requests.RequestException, UnicodeError, ValueError, RecursionError):
            raise MarketDataError("Horizon request failed or returned invalid JSON.") from None

    def bounds(self):
        root = self.read("/")
        if root.get("network_passphrase") != PASSPHRASES[self.network]:
            raise MarketDataError("Horizon network identity mismatch.")
        bounds = []
        for field in ("history_elder_ledger", "history_latest_ledger"):
            seq = _integer(root.get(field), "ledger sequence")
            if not seq:
                raise MarketDataError("Invalid Horizon retained ledger range.")
            row = self.read(f"/ledgers/{seq}")
            if _integer(row.get("sequence"), "ledger sequence") != seq:
                raise MarketDataError("Horizon returned the wrong ledger.")
            closed = _timestamp(row.get("closed_at"))
            if closed < 0:
                raise MarketDataError("Invalid ledger coverage response.")
            bounds.append({"sequence": seq, "closed_at": closed})
        if bounds[0]["sequence"] > bounds[1]["sequence"] or bounds[0]["closed_at"] > bounds[1]["closed_at"]:
            raise MarketDataError("Inconsistent Horizon ledger coverage.")
        return {"earliest": bounds[0], "latest": bounds[1]}


def _pair_params(base, quote):
    params = {}
    for prefix, (code, issuer) in (("base", base), ("counter", quote)):
        params[f"{prefix}_asset_type"] = "native" if issuer is None else (
            "credit_alphanum4" if len(code) <= 4 else "credit_alphanum12")
        if issuer is not None:
            params[f"{prefix}_asset_code"] = code
            params[f"{prefix}_asset_issuer"] = issuer
    return params


def _verify_scope(body, host, params):
    # Never follow the provider's pagination links. Only verify the self echo.
    try:
        href = body["_links"]["self"]["href"]
        url = urlsplit(href)
        origin = urlsplit(host)
        actual = parse_qs(url.query, keep_blank_values=True, max_num_fields=30)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise MarketDataError("Horizon response has no verifiable market scope.") from None
    if (url.scheme != "https" or url.netloc != origin.netloc or
            url.path != "/trade_aggregations" or url.fragment):
        raise MarketDataError("Horizon echoed a different endpoint.")
    if any(actual.get(key) != [str(value)] for key, value in params.items()):
        raise MarketDataError("Horizon echoed a different asset pair or candle window.")
    if any(k in actual and k not in params for k in
           ("base_asset_code", "base_asset_issuer", "counter_asset_code", "counter_asset_issuer", "offset")):
        raise MarketDataError("Horizon echoed unexpected asset or offset filters.")


def _candle(row, start, end, interval):
    if not isinstance(row, dict):
        raise MarketDataError("Invalid Horizon aggregation record.")
    stamp = _integer(row.get("timestamp"), "timestamp")
    if stamp % (interval * 1000) or not start * 1000 <= stamp < end * 1000:
        raise MarketDataError("Horizon returned an out-of-window or unaligned candle.")
    if _integer(row.get("trade_count"), "trade count") == 0:
        raise MarketDataError("Horizon returned a zero-trade aggregation.")
    with localcontext(Context(prec=48)):
        values = {key: _number(row.get(key), key, positive=True)
                  for key in ("open", "high", "low", "close")}
        volume = _number(row.get("base_volume"), "base volume", positive=True, places=7)
        _number(row.get("counter_volume"), "counter volume", positive=True, places=7)
        if values["low"] > min(values["open"], values["close"]) or values["high"] < max(values["open"], values["close"]):
            raise MarketDataError("Inconsistent Horizon OHLC evidence.")
    return {"open_time": stamp // 1000, **{key: format(value, "f") for key, value in values.items()},
            "volume": format(volume, "f")}


def _rollup(rows, interval, provider_interval):
    if interval == provider_interval:
        return rows
    count = interval // provider_interval
    result = []
    with localcontext(Context(prec=48)):
        for index in range(0, len(rows), count):
            group = rows[index:index + count]
            if len(group) != count:
                raise MarketDataError("Incomplete 4-hour component window.")
            result.append({"open_time": group[0]["open_time"],
                           "open": group[0]["open"], "close": group[-1]["close"],
                           "high": format(max(Decimal(r["high"]) for r in group), "f"),
                           "low": format(min(Decimal(r["low"]) for r in group), "f"),
                           "volume": format(sum((Decimal(r["volume"]) for r in group), Decimal(0)), "f")})
    return result


def _validate_window(start, end, interval):
    if (type(interval) is not int or interval not in RESOLUTIONS or type(start) is not int
            or type(end) is not int or start <= 0 or end <= start or start % interval
            or end % interval or end > int(datetime.now(timezone.utc).timestamp())):
        raise MarketDataError("Choose an aligned, fully historical UTC window and supported resolution.")
    provider_interval = 3600 if interval == 14400 else interval
    if (end - start) // interval < 35 or (end - start) // provider_interval > MAX_PROVIDER_CANDLES:
        raise MarketDataError("Request 35–5,000 candles (maximum 5,000 underlying provider buckets).")
    return provider_interval


def _covered(bounds, start, end):
    if bounds["earliest"]["closed_at"] > start:
        raise MarketDataError("Requested start predates Horizon retained ledger coverage.")
    if bounds["latest"]["closed_at"] < end:
        raise MarketDataError("Horizon has not ingested through the requested end.")


def acquire_history(network, base, quote, interval, start, end, *, getter=None, cancelled=None):
    """Return a compatible dataset only when the entire requested window is covered.

    The receipt documents TLS-provider responses and continuity, not a signed
    attestation, independently verified asset issuer or redistribution license.
    """
    if not isinstance(network, str) or network not in HORIZON:
        raise MarketDataError("Unsupported Stellar network.")
    base_id, quote_id = _asset(base), _asset(quote)
    if base_id == quote_id:
        raise MarketDataError("Base and quote must be different assets.")
    provider_interval = _validate_window(start, end, interval)
    expected = (end - start) // provider_interval
    session = requests.Session() if getter is None else None
    reader = _HorizonReader(network, getter or session.get, cancelled)
    receipt = {
        "status": "blocked", "network": network, "provider": reader.host,
        "base": dict(zip(("code", "issuer"), base_id)),
        "quote": dict(zip(("code", "issuer"), quote_id)),
        "start": start, "end_exclusive": end, "interval_seconds": interval,
        "provider_interval_seconds": provider_interval, "expected_provider_candles": expected,
        "observed_provider_candles": 0, "missing_count": None, "missing_sample": [],
        "dataset_sha256": None, "responses": reader.responses,
        "verification": "provider_response_and_continuity_only",
        "licensing": "not_independently_verified",
    }
    found = {}
    try:
        initial = reader.bounds()
        receipt["ledger_bounds_before"] = initial
        _covered(initial, start, end)
        pair = _pair_params(base_id, quote_id)
        for left in range(start, end, PAGE_BUCKETS * provider_interval):
            right = min(end, left + PAGE_BUCKETS * provider_interval)
            params = {**pair, "resolution": provider_interval * 1000, "start_time": left * 1000,
                      "end_time": right * 1000, "order": "asc", "limit": PAGE_BUCKETS}
            body = reader.read("/trade_aggregations", params)
            _verify_scope(body, reader.host, params)
            rows = _records(body)
            if len(rows) > PAGE_BUCKETS:
                raise MarketDataError("Horizon returned too many aggregation records.")
            previous = None
            for row in rows:
                candle = _candle(row, left, right, provider_interval)
                at = candle["open_time"]
                if at in found or (previous is not None and at <= previous):
                    raise MarketDataError("Duplicate or out-of-order Horizon candle.")
                found[at], previous = candle, at
                receipt["observed_provider_candles"] = len(found)
        missing = [at for at in range(start, end, provider_interval) if at not in found]
        receipt["missing_count"], receipt["missing_sample"] = len(missing), missing[:20]
        if missing:
            raise MarketDataError("Historical coverage has missing buckets; no dataset was published.")
        final = reader.bounds()
        receipt["ledger_bounds_after"] = final
        _covered(final, start, end)
        if (final["latest"]["sequence"] < initial["latest"]["sequence"]
                or final["latest"]["closed_at"] < initial["latest"]["closed_at"]):
            raise MarketDataError("Horizon ledger head moved backwards during acquisition.")
        _check_budget(reader.started, cancelled)
        rows = _rollup([found[t] for t in sorted(found)], interval, provider_interval)
        source = f"Stellar Horizon {network} trade aggregations; coverage receipt separate; license unverified"
        dataset = json.dumps({"network": network, "base": receipt["base"], "quote": receipt["quote"],
                              "interval_seconds": interval, "source": source, "candles": rows},
                             sort_keys=True, separators=(",", ":")).encode()
        parse_dataset(dataset, end)
        receipt["status"] = "coverage_validated"
        receipt["dataset_sha256"] = hashlib.sha256(dataset).hexdigest()
        receipt["dataset_candle_count"] = len(rows)
        return CoverageResult(dataset, receipt)
    except ResearchError as exc:
        receipt["reason"] = str(exc)
        return CoverageResult(None, receipt)
    finally:
        if session is not None:
            session.close()
        receipt["observed_at"] = datetime.now(timezone.utc).isoformat()


def write_new_bytes(path, data):
    """Atomic publication of a new local artifact without overwriting records."""
    target = Path(path)
    temp = None
    try:
        with NamedTemporaryFile(mode="wb", dir=target.parent, prefix=".stellarbot-data-", delete=False) as file:
            temp = Path(file.name)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if os.name == "nt":
            # Windows rename is atomic on the same volume and refuses existing targets.
            os.rename(temp, target)
        else:
            os.link(temp, target)
    except FileExistsError:
        raise MarketDataError("Output file already exists; choose a new filename.") from None
    except OSError:
        raise MarketDataError("Could not safely save the dataset or receipt.") from None
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
