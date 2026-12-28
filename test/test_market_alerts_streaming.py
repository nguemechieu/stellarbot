"""Offline regressions and existing watchlist entrypoint tests."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Event
from types import SimpleNamespace
import json

import pytest
from stellar_sdk import Keypair

from stellarbot_app.market_alerts_streaming import (
    AlertMonitor, MAX_EVENT_BYTES, dump_rules, event_payloads, load_rules, make_rule, stream_market,
)
from stellarbot_app.market_watchlist import WatchReport, WatchRow, exact_pair, pair_text
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
ISSUER = Keypair.from_raw_ed25519_seed(bytes([3])*32).public_key
PAIR = exact_pair("XLM", "USD:"+ISSUER)
IDENTITY = pair_text(PAIR)


def observation(value, seconds, state="READY", network="testnet"):
    row = WatchRow(IDENTITY, state, NOW+timedelta(seconds=seconds), midpoint=Decimal(value), spread_bps=Decimal(value))
    return WatchReport(network, 101, NOW, (row,))


@pytest.mark.parametrize("metric", ["midpoint", "spread_bps"])
@pytest.mark.parametrize("condition,values", [("above", ("3","5","6","4","5")), ("below", ("7","5","4","6","5"))])
def test_crossings_and_dedup(metric, condition, values):
    rule = make_rule(IDENTITY, metric, condition, "5")
    monitor = AlertMonitor("testnet", [rule])
    results = [len(monitor.observe(observation(value, i), NOW+timedelta(seconds=i))) for i,value in enumerate(values)]
    assert results == [0,1,0,0,1]
    assert not monitor.observe(observation(values[-1],4),NOW+timedelta(seconds=4))


def test_stale_missing_crossed_and_network_baseline():
    monitor = AlertMonitor("testnet", [make_rule(IDENTITY,"midpoint","above","5")])
    assert not monitor.observe(observation("2",0),NOW)
    assert not monitor.observe(observation("6",1,state="CROSSED"),NOW+timedelta(seconds=1))
    assert not monitor.observe(observation("6",2),NOW+timedelta(seconds=2))
    assert not monitor.observe(observation("2",3,network="mainnet"),NOW+timedelta(seconds=3))
    assert not monitor.observe(observation("6",4),NOW+timedelta(seconds=4))
    assert not monitor.observe(observation("2",5),NOW+timedelta(seconds=5))
    assert not monitor.observe(observation("6",6),NOW+timedelta(seconds=200))
    assert not monitor.observe(observation("6",7),NOW+timedelta(seconds=7))


def test_rule_roundtrip_and_input_bounds():
    rule = make_rule(IDENTITY,"midpoint","above","1.234567")
    assert load_rules(dump_rules([rule,rule])) == [rule]
    assert not load_rules("malformed")
    assert not load_rules(dump_rules([rule]*33))
    for bad in ("NaN","Infinity","-1","0","1e3","12345678901234567"):
        with pytest.raises(ValueError):
            make_rule(IDENTITY,"midpoint","above",bad)
    assert make_rule(IDENTITY,"spread_bps","below","0").threshold == 0


def test_sse_handles_real_horizon_open_event_heartbeat_and_split_chunks():
    chunks = [b'retry: 1000\nevent: op',b'en\ndata: "hello"\n\n: heartbeat\n',
              b'data: {"a":\r\n',b'data: 1}\r\n\r\n']
    assert list(event_payloads(chunks,Event(),10,lambda:0)) == [{"a":1}]
    with pytest.raises(WalletOperationError):
        list(event_payloads([b"x"*(MAX_EVENT_BYTES+1)],Event(),10,lambda:0))
    with pytest.raises(WalletOperationError):
        list(event_payloads([b"event: error\ndata: {}\n\n"],Event(),10,lambda:0))
    stopped=Event(); stopped.set()
    assert list(event_payloads(chunks,stopped,10,lambda:0)) == []


class Response:
    status_code = 200
    def __init__(self, data, sse=False):
        self.data = data
        self.headers = {"Content-Type":"text/event-stream; charset=utf-8"} if sse else {"Content-Type":"application/json"}
        self.sse = sse
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def iter_content(self, _):
        if self.sse:
            yield b'event: open\ndata: "hello"\n\n'
            yield b"data: "+json.dumps(self.data).encode()+b"\n\n"
        else:
            yield json.dumps(self.data).encode()


def provider(calls, wrong_network=False, wrong_pair=False, unsupported=False):
    asset = {"asset_type":"credit_alphanum4","asset_code":"USD","asset_issuer":ISSUER}
    native = {"asset_type":"native"}
    def get(url,**kwargs):
        calls.append((url,kwargs))
        assert kwargs["allow_redirects"] is False
        assert url.startswith("https://")
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["mainnet" if wrong_network else "testnet"]})
        if url.endswith("/ledgers"):
            return Response({"_embedded":{"records":[{"sequence":101,"closed_at":NOW.isoformat()}]}})
        assert url.endswith("/order_book")
        assert kwargs["headers"] == {"Accept":"text/event-stream"}
        assert kwargs["params"]["buying_asset_issuer"] == ISSUER
        level={"price_r":{"n":1,"d":2},"amount":"10.0"}
        return Response({"base":asset if wrong_pair else native,"counter":asset,"bids":[level],"asks":[level]},not unsupported)
    return get


def test_stream_identity_content_type_and_cancellation():
    calls=[]; reports=[]; cancel=Event()
    def publish(report):
        reports.append(report)
        cancel.set()
    assert stream_market("testnet",PAIR,publish,cancel,getter=provider(calls),now=lambda:NOW,clock=lambda:0) == "Stream stopped."
    assert len(calls)==3 and len(reports)==1
    assert reports[0].rows[0].midpoint == Decimal(".5")


@pytest.mark.parametrize("options", [{"wrong_network":True},{"wrong_pair":True},{"unsupported":True}])
def test_stream_reconnect_budget_and_no_false_observation(options):
    class Cancel:
        def __init__(self): self.waits=[]
        def is_set(self): return False
        def wait(self,seconds): self.waits.append(seconds); return False
    cancel=Cancel(); calls=[]
    result=stream_market("testnet",PAIR,lambda _:pytest.fail("Invalid observation"),cancel,getter=provider(calls,**options),now=lambda:NOW,clock=lambda:0)
    assert "unavailable" in result and cancel.waits==[1,2]
    assert len(calls)==(3 if options.get("wrong_network") else 9)


def test_existing_watchlist_alert_storage_and_offline_scope(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
    app=QApplication.instance() or QApplication([])
    settings=QSettings(str(tmp_path/"alerts.ini"),QSettings.Format.IniFormat)
    ctl=SimpleNamespace(bot=object(), network="testnet", account_id=ISSUER, offline=True)
    dlg=MarketWatchlistDialog(None,ctl,[PAIR],settings=settings)
    dlg.table.selectRow(0)
    assert not dlg.stream.isEnabled()
    dlg.alert_threshold.setText("1.2")
    dlg._add_alert()
    assert len(dlg.alerts.rules)==1
    dlg.reject()
    again=MarketWatchlistDialog(None,ctl,[PAIR],settings=settings)
    assert len(again.alerts.rules)==1
    ctl.network="mainnet"
    isolated=MarketWatchlistDialog(None,ctl,[PAIR],settings=settings)
    assert not isolated.alerts.rules
    again.reject(); isolated.reject()


def test_watchlist_stream_scope_and_stop(tmp_path):
    from time import monotonic, sleep
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
    app=QApplication.instance() or QApplication([])
    settings=QSettings(str(tmp_path/"stream.ini"),QSettings.Format.IniFormat)
    ctl=SimpleNamespace(bot=object(),network="testnet",account_id=ISSUER,offline=False)
    started=Event()
    def stream(network,pair,publish,cancel):
        assert network=="testnet" and pair==PAIR
        now=datetime.now(timezone.utc)
        row=WatchRow(IDENTITY,"READY",now,midpoint=Decimal("1"))
        publish(WatchReport(network,101,now,(row,)))
        started.set()
        cancel.wait(3)
        return "Stream stopped."
    dlg=MarketWatchlistDialog(None,ctl,[PAIR,PAIR[::-1]],settings=settings,streamer=stream)
    dlg.table.selectRow(0)
    dlg._toggle_stream()
    assert started.wait(2)
    dlg._drain_stream()
    assert [r.state for r in dlg.report.rows]==["READY","NOT_SCANNED"]
    assert not dlg.refresh.isEnabled() and not dlg.auto.isEnabled()
    dlg._toggle_stream()
    deadline=monotonic()+3
    while dlg.stream_cancel is not None and monotonic()<deadline:
        app.processEvents()
        sleep(.01)
    assert dlg.stream_cancel is None and dlg.refresh.isEnabled()
    dlg.reject()
