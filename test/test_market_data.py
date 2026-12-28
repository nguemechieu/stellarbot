import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlencode

import pytest
import requests
from stellar_sdk import Keypair, Network

from stellarbot_app.market_data import (
    MarketDataError, acquire_history, asset_argument, write_new_bytes, MAX_RESPONSE_BYTES,
)
from stellarbot_app.research import ResearchError, parse_dataset, run_research
import stellarbot_app.market_data_cli as cli

BASE = asset_argument("XLM")
ISSUER = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key
QUOTE = asset_argument("USDC:" + ISSUER)
START = 1767225600
END = START + 48 * 3600


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Response:
    def __init__(self, body=None, status=200, payload=None):
        self.status_code = status
        self.raw = payload if payload is not None else json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def iter_content(self, chunk_size):
        yield self.raw


class Provider:
    def __init__(self, mutate=None, root=None, ledger=None, status=200):
        self.calls = []
        self.mutate = mutate
        self.root = root or {}
        self.ledger = ledger or {}
        self.status = status

    def __call__(self, url, *, params, timeout, allow_redirects, stream):
        assert timeout == (8, 12)
        assert allow_redirects is False and stream
        assert url.startswith("https://horizon-testnet.stellar.org/")
        self.calls.append((url, dict(params)))
        path = url.split(".org", 1)[1]
        if path == "/":
            return Response({"network_passphrase": Network.TESTNET_NETWORK_PASSPHRASE,
                             "history_elder_ledger": 1, "history_latest_ledger": 9000} | self.root)
        if path.startswith("/ledgers/"):
            seq = int(path.rsplit("/", 1)[1])
            return Response({"sequence": seq,
                             "closed_at": iso(START - 86400 if seq == 1 else START + 100000000)}
                            | self.ledger)
        assert path == "/trade_aggregations"
        rows = [{"timestamp": str(t), "trade_count": "4", "open": "2.0000000",
                 "high": "3.0000000", "low": "1.0000000", "close": "2.0000000",
                 "base_volume": "100.0000000", "counter_volume": "200.0000000"}
                for t in range(params["start_time"], params["end_time"], params["resolution"])]
        body = {"_links": {"self": {"href": url + "?" + urlencode(params)},
                           "next": {"href": "https://malicious.example/no"}},
                "_embedded": {"records": rows}}
        if self.mutate:
            self.mutate(body)
        return Response(body, status=self.status)


def acquire(provider=None, *, interval=3600, start=START, end=END):
    return acquire_history("testnet", BASE, QUOTE, interval, start, end,
                           getter=provider or Provider())


def test_complete_and_exact_source_scope():
    provider = Provider()
    result = acquire(provider)
    assert result.receipt["status"] == "coverage_validated"
    assert result.receipt["missing_count"] == 0
    assert result.receipt["dataset_candle_count"] == 48
    assert result.receipt["dataset_sha256"] == hashlib.sha256(result.dataset).hexdigest()
    assert len(result.receipt["responses"]) == 7
    dataset = parse_dataset(result.dataset, END)
    assert dataset.base == ("XLM", None) and dataset.quote == ("USDC", ISSUER)
    assert run_research(result.dataset, END)["candle_count"] == 48
    call = next(params for url, params in provider.calls if url.endswith("trade_aggregations"))
    assert call["start_time"] == START * 1000 and call["end_time"] == END * 1000
    assert call["counter_asset_issuer"] == ISSUER
    assert "base_asset_issuer" not in call
    assert all("malicious" not in url for url, _ in provider.calls)


def test_disjoint_bounded_pages_and_four_hour_rollup():
    provider = Provider()
    result = acquire(provider, interval=14400, end=START + 240 * 3600)
    assert result.receipt["status"] == "coverage_validated"
    assert result.receipt["observed_provider_candles"] == 240
    parsed = parse_dataset(result.dataset, START + 240 * 3600)
    assert len(parsed.candles) == 60
    assert parsed.candles[0].volume == 400
    calls = [p for u, p in provider.calls if u.endswith("trade_aggregations")]
    assert len(calls) == 2
    assert calls[0]["end_time"] == calls[1]["start_time"]
    assert all(p["resolution"] == 3600000 for p in calls)


@pytest.mark.parametrize("case", ["gap", "wrong_pair", "duplicate", "bad_volume", "zero_trades", "out_of_window",
                                  "malicious_echo", "wrong_price", "extra_issuer"])
def test_fail_closed_on_bad_candles_or_scope(case):
    def mutate(body):
        rows = body["_embedded"]["records"]
        if case == "gap":
            rows.pop(2)
        elif case == "wrong_pair":
            body["_links"]["self"]["href"] = body["_links"]["self"]["href"].replace("USDC", "EURC")
        elif case == "duplicate":
            rows.insert(1, rows[0])
        elif case == "bad_volume":
            rows[0]["base_volume"] = "NaN"
        elif case == "zero_trades":
            rows[0]["trade_count"] = "0"
        elif case == "out_of_window":
            rows[-1]["timestamp"] = str(END * 1000)
        elif case == "malicious_echo":
            body["_links"]["self"]["href"] = "https://example.com/trade_aggregations"
        elif case == "wrong_price":
            rows[0]["low"] = "4"
        else:
            body["_links"]["self"]["href"] += "&base_asset_issuer=" + ISSUER
    result = acquire(Provider(mutate))
    assert result.dataset is None
    assert result.receipt["status"] == "blocked"
    assert result.receipt["dataset_sha256"] is None
    if case == "gap":
        assert result.receipt["missing_count"] == 1
        assert result.receipt["missing_sample"] == [START + 2 * 3600]


def test_ledger_network_and_time_coverage():
    assert "identity" in acquire(Provider(root={"network_passphrase": "wrong"})).receipt["reason"]
    assert "start predates" in acquire(Provider(ledger={"closed_at": iso(START + 1)})).receipt["reason"]
    assert "not ingested" in acquire(Provider(ledger={"closed_at": iso(START - 1)})).receipt["reason"]
    assert "wrong ledger" in acquire(Provider(ledger={"sequence": 22})).receipt["reason"]


def test_rate_limit_transport_invalid_json_and_cancel():
    result = acquire(Provider(status=429))
    assert result.dataset is None and "rate limit" in result.receipt["reason"]
    def timeout(*a, **k):
        raise requests.Timeout("private details")
    result = acquire(timeout)
    assert "private details" not in result.receipt["reason"]
    result = acquire(lambda *a, **k: Response(payload=b"bad json"))
    assert result.dataset is None and "JSON" in result.receipt["reason"]
    result = acquire(lambda *a, **k: Response(payload=b"x" * (MAX_RESPONSE_BYTES + 1)))
    assert "size limit" in result.receipt["reason"]
    result = acquire_history("testnet", BASE, QUOTE, 3600, START, END,
                             getter=lambda *a, **k: pytest.fail("request after cancellation"),
                             cancelled=lambda: True)
    assert "cancelled" in result.receipt["reason"]


@pytest.mark.parametrize("interval,start,end", [(42, START, END), (3600, START+1, END),
                                                   (3600, START, START+3600),
                                                   (60, START, START+60*5001)])
def test_invalid_request_no_network(interval, start, end):
    with pytest.raises(ResearchError):
        acquire(lambda *a, **k: pytest.fail("invalid request contacted provider"), interval=interval,
                start=start, end=end)


def test_asset_identity_and_cli_export(tmp_path, monkeypatch, capsys):
    with pytest.raises(MarketDataError):
        asset_argument("USDC")
    with pytest.raises(ResearchError):
        asset_argument("USDC:invalid")
    with pytest.raises(MarketDataError):
        acquire_history("testnet", BASE, BASE, 3600, START, END)
    output, receipt = tmp_path / "candles.json", tmp_path / "coverage.json"
    monkeypatch.setattr(cli, "acquire_history", lambda *args: acquire())
    args = ["--base", "XLM", "--quote", "USDC:"+ISSUER, "--interval", "3600",
            "--start", str(START), "--end", str(END), "--output", str(output), "--receipt", str(receipt)]
    assert cli.main(args) == 0
    evidence = json.loads(receipt.read_text())
    assert evidence["dataset_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert json.loads(capsys.readouterr().out) == evidence
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2
    with pytest.raises(MarketDataError):
        write_new_bytes(output, b"replace")
    assert hashlib.sha256(output.read_bytes()).hexdigest() == evidence["dataset_sha256"]
    with pytest.raises(MarketDataError):
        write_new_bytes(tmp_path / "missing" / "dataset.json", b"data")


def test_blocked_receipt_without_dataset(tmp_path, monkeypatch, capsys):
    output, receipt = tmp_path / "candles.json", tmp_path / "coverage.json"
    monkeypatch.setattr(cli, "acquire_history", lambda *args: acquire(Provider(status=429)))
    assert cli.main(["--base", "XLM", "--quote", "USDC:"+ISSUER, "--interval", "3600",
                    "--start", str(START), "--end", str(END), "--output", str(output),
                    "--receipt", str(receipt)]) == 3
    assert not output.exists()
    assert json.loads(receipt.read_text())["status"] == "blocked"


def test_public_network_identity_is_not_password_hash_and_market_digest_preserved():
    from stellarbot_app.market_data import _HorizonReader
    def provider(url,**kwargs):
        if url.endswith(".org/"):
            return Response({"network_passphrase":Network.TESTNET_NETWORK_PASSPHRASE,
                             "history_elder_ledger":1,"history_latest_ledger":20})
        return Response({"_embedded":{"records":[]}})
    reader=_HorizonReader("testnet",provider,None)
    reader.read("/")
    evidence=reader.responses[-1]
    assert evidence["network_identity_verified"] is True
    assert "network_passphrase" not in evidence and "response_sha256" not in evidence
    reader.read("/trades")
    assert reader.responses[-1]["response_sha256"]==hashlib.sha256(
        json.dumps({"_embedded":{"records":[]}}).encode()).hexdigest()


@pytest.mark.parametrize("path",["/","/trades","/trade_aggregations"])
def test_credential_bearing_unexpected_public_response_never_fingerprinted(path):
    from stellarbot_app.market_data import _HorizonReader
    reader=_HorizonReader("testnet",lambda *a,**k:Response({"nested":[{"private_key":"synthetic"}]}),None)
    with pytest.raises(MarketDataError,match="credential-like"):
        reader.read(path)
    assert not reader.responses
    with pytest.raises(MarketDataError,match="Unsupported"):
        reader.read("/accounts/not-a-public-market-endpoint")
