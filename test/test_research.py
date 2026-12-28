from decimal import Decimal as D, localcontext
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from stellar_sdk import Keypair

from stellarbot_app.research import (
    Candle, Dataset, MacdRsi, ResearchConfig, ResearchError,
    _simulate, parse_dataset, run_research, read_dataset, MAX_BYTES,
)

ISSUER = Keypair.from_raw_ed25519_public_key(bytes([2]) * 32).public_key
ISSUER2 = Keypair.from_raw_ed25519_public_key(bytes([3]) * 32).public_key
AS_OF = 60 * 100


def fixture(closes=None):
    closes = closes or ["2"] * 40
    return {"network": "testnet", "base": {"code": "XLM", "issuer": None},
            "quote": {"code": "USDC", "issuer": ISSUER}, "interval_seconds": 60,
            "source": "synthetic regression fixture, NOT market data",
            "candles": [{"open_time": i * 60, "open": str(c), "high": str(c),
                         "low": str(c), "close": str(c), "volume": "1000"}
                        for i, c in enumerate(closes)]}


def raw(data):
    return json.dumps(data, sort_keys=True).encode()


def test_flat_no_trades_and_exact_reproduction():
    data = raw(fixture())
    a = run_research(data, AS_OF)
    b = run_research(data, AS_OF)
    assert a == b
    assert a["status"] == "no_trades"
    assert a["signal_count"] == a["simulated_fill_count"] == 0
    assert D(a["ending_equity_quote"]) == 100 and D(a["return_fraction"]) == 0
    assert a["source_verification"] == "user_supplied_unverified"
    assert a["mode"] == "offline_paper_research"
    assert a["dataset_sha256"] != a["configuration_sha256"]
    changed = run_research(data, AS_OF, ResearchConfig(fee_bps="1"))
    assert changed["configuration_sha256"] != a["configuration_sha256"]
    assert changed["dataset_sha256"] == a["dataset_sha256"]


@pytest.mark.parametrize("key,value", [
    ("network", "evm"), ("network", []), ("interval_seconds", 42), ("interval_seconds", True),
    ("source", ""), ("source", "a" * 201), ("base", {"code": "XLM"}),
    ("base", {"code": "USD", "issuer": "bad"}),
    ("base", {"code": "USDC", "issuer": ISSUER}),
    ("candles", []),
])
def test_invalid_metadata(key, value):
    document = fixture()
    document[key] = value
    with pytest.raises(ResearchError):
        parse_dataset(raw(document), AS_OF)


@pytest.mark.parametrize("key,value", [
    ("open_time", 1), ("open_time", -60), ("open_time", True), ("open_time", 120),
    ("open", "0"), ("open", "NaN"), ("open", 2), ("low", "3"),
    ("high", "1"), ("volume", "-1"), ("volume", "0.000000001"),
])
def test_invalid_candle(key, value):
    document = fixture()
    document["candles"][1][key] = value
    with pytest.raises(ResearchError):
        parse_dataset(raw(document), AS_OF)


def test_history_gaps_and_future_and_duplicate_json():
    data = fixture()
    del data["candles"][10]
    with pytest.raises(ResearchError, match="Missing"):
        parse_dataset(raw(data), AS_OF)
    with pytest.raises(ResearchError, match="unfinished"):
        parse_dataset(raw(fixture()), 39 * 60)
    with pytest.raises(ResearchError, match="JSON"):
        parse_dataset(b'{"network":"testnet","network":"mainnet"}', AS_OF)
    with pytest.raises(ResearchError):
        parse_dataset(raw(fixture()), True)
    with pytest.raises(ResearchError, match="future"):
        parse_dataset(raw(fixture()), 253402300799)
    with pytest.raises(ResearchError):
        parse_dataset(b"x" * (MAX_BYTES + 1), AS_OF)


def test_same_code_different_issuer_is_distinct():
    document = fixture()
    document["base"] = {"code": "USDC", "issuer": ISSUER2}
    d = parse_dataset(raw(document), AS_OF)
    assert d.base != d.quote


@pytest.mark.parametrize("config", [
    ResearchConfig(initial_cash="0"), ResearchConfig(initial_cash="1.000000001"),
    ResearchConfig(fee_bps="1001"), ResearchConfig(slippage_bps="1001"),
    ResearchConfig(max_exposure="1.01"), ResearchConfig(drawdown_limit="0"),
    ResearchConfig(volume_participation="2"), ResearchConfig(fee_bps="NaN"),
])
def test_invalid_configs(config):
    with pytest.raises(ResearchError):
        run_research(raw(fixture()), AS_OF, config)


class Script:
    def __init__(self, decisions):
        self.decisions = iter(decisions)

    def observe(self, _):
        return next(self.decisions, None)


def simulation(candles, decisions, **kwargs):
    data = Dataset("testnet", ("XLM", None), ("USDC", ISSUER), 60, "fixture",
                   tuple(Candle(i * 60, D(op), D(max(D(op), D(cl))), D(min(D(op), D(cl))),
                                D(cl), D(vol)) for i, (op, cl, vol) in enumerate(candles)),
                   "fixture", AS_OF)
    cfg = ResearchConfig(initial_cash="100", fee_bps=kwargs.get("fee", "0"),
                         slippage_bps=kwargs.get("slip", "0"),
                         max_exposure=kwargs.get("exposure", "0.5"),
                         drawdown_limit=kwargs.get("dd", "1"),
                         volume_participation=kwargs.get("participation", "1"))
    with localcontext() as ctx:
        ctx.prec = 48
        return _simulate(data, cfg, Script(decisions))


def test_causal_funded_spot_buy_sell_no_short_and_no_final_fill():
    report = simulation([("2","2","100"), ("4","4","100"), ("8","8","100"),
                         ("8","8","100")], ["BUY", "SELL", "SELL", "BUY"])
    buy, sell = report["fills"]
    assert buy["signal_at"] == 60 and buy["filled_at"] == 60
    assert D(buy["price"]) == 4 and D(buy["quantity"]) == D("12.5")
    assert D(buy["quote_cash"]) == 50
    assert D(sell["price"]) == 8 and D(sell["base_position"]) == 0
    assert D(report["ending_equity_quote"]) == 150
    assert report["blocked_signal_or_fill_count"] == 1
    assert report["unfilled_final_intent"] == "BUY"
    assert report["simulated_fill_count"] == 2


def test_costs_and_prior_volume_not_future_volume():
    result = simulation([("2","2","2"), ("2","2","999999"), ("2","2","100")],
                        ["BUY", "SELL"], fee="100", slip="100", participation="0.5")
    buy, sell = result["fills"]
    assert D(buy["quantity"]) == 1 # uses 2 units from prior completed candle
    assert D(buy["price"]) == D("2.02")
    assert D(sell["price"]) == D("1.98")
    assert D(result["transaction_cost_quote"]) == D("0.04")
    assert D(result["ending_quote_cash"]) == D("99.92")


def test_zero_liquidity_and_zero_cost_rounding_never_fabricate_fill():
    result = simulation([("2","2","0"), ("2","2","0"), ("2","2","0")],
                        ["BUY","SELL"])
    assert result["status"] == "no_trades"
    assert result["blocked_signal_or_fill_count"] == 2
    assert D(result["ending_equity_quote"]) == 100


def test_drawdown_stops_new_exposure_and_partial_exit():
    result = simulation([("2","2","100"), ("2","1","1"), ("1","1","2"),
                         ("1","1","100"), ("1","1","100"), ("1","1","100")],
                        ["BUY","BUY","BUY","BUY"], dd="0.1")
    assert result["circuit_breaker_triggered"]
    assert result["risk_events"][0]["at"] == 120
    assert [r["side"] for r in result["fills"]] == ["BUY","SELL","SELL","SELL"]
    assert [D(r["quantity"]) for r in result["fills"]] == [25,1,2,22]
    assert D(result["ending_base_position"]) == 0
    assert D(result["max_drawdown_fraction"]) == D("0.25")
    assert D(result["ending_equity_quote"]) == 75


def test_unliquidated_position_is_explicit():
    result = simulation([("2","2","100"), ("2","1","0")], ["BUY"], dd="0.1")
    assert result["unfilled_final_intent"] == "SELL"
    assert D(result["ending_base_position"]) == 25
    assert D(result["ending_equity_quote"]) == 75


def test_macd_rsi_warmup_and_future_independence():
    closes = [D(100 - i) for i in range(35)] + [D("66.1") + D(i) / 10 for i in range(15)]
    one, two = MacdRsi(), MacdRsi()
    prefix = [one.observe(price) for price in closes[:40]]
    assert prefix[:33] == [None] * 33
    all_signals = [two.observe(price) for price in closes]
    assert prefix == all_signals[:40]
    assert "BUY" in all_signals
    assert MacdRsi.ema(D(10), D(13), 2) == 12


def test_real_cli_offline_and_invalid_file(tmp_path):
    dataset = tmp_path / "candles.json"
    dataset.write_bytes(raw(fixture()))
    assert read_dataset(dataset) == raw(fixture())
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    cmd = [sys.executable, "-m", "stellarbot", "research", "--dataset", str(dataset),
           "--as-of", str(AS_OF)]
    result = subprocess.run(cmd, capture_output=True, text=True, env=env, check=True)
    assert json.loads(result.stdout)["status"] == "no_trades"
    dataset.unlink()
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert result.returncode == 2 and "Cannot read" in result.stderr
