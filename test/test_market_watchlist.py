import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from stellar_sdk import Asset, Keypair, TransactionEnvelope

from stellarbot_app.market_watchlist import (
    MAX_WATCH, exact_pair, pair_text, parse_book, scan_watchlist, terminal_pairs, load_watchlist,
)
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError
from stellarbot_app.dex_orders import prepare_limit

ACCOUNT=Keypair.from_raw_ed25519_seed(bytes(32)).public_key
ISSUER=Keypair.from_raw_ed25519_seed(bytes([1])*32).public_key
ISSUER2=Keypair.from_raw_ed25519_seed(bytes([2])*32).public_key
BTC="BTCLN:"+ISSUER
USD="USDC:"+ISSUER2
NOW=datetime(2026,12,28,12,0,tzinfo=timezone.utc)
PAIR=exact_pair(BTC,USD)
XLM=Asset.native()


def identity(value):
    return {"asset_type":"native"} if value.is_native() else {
        "asset_type":"credit_alphanum4" if len(value.code)<=4 else "credit_alphanum12",
        "asset_code":value.code,"asset_issuer":value.issuer,
    }


def level(n,d):
    return {"price_r":{"n":n,"d":d},"price":"0.0000000","amount":"10.0000000"}


def payload(pair=PAIR,bids=None,asks=None):
    return {"base":identity(pair[0]),"counter":identity(pair[1]),
            "bids":[level(1,2)] if bids is None else bids,
            "asks":[level(3,5)] if asks is None else asks}


class Response:
    status_code=200
    def __init__(self,data):
        self.data=data
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def iter_content(self,*args):
        yield json.dumps(self.data).encode()


def test_terminal_pairs_include_issued_issued_without_changing_input():
    original=[(XLM,PAIR[0]),(XLM,PAIR[1])]
    result=terminal_pairs(original)
    assert result[:2]==tuple(original)
    assert PAIR in result and PAIR[::-1] in result
    assert len(result)==6 and len(original)==2
    with pytest.raises(WalletOperationError):
        exact_pair(USD,USD)
    with pytest.raises(WalletOperationError):
        exact_pair("BTCLN",USD)


def test_exact_rational_mid_spread_and_scope():
    row=parse_book(PAIR,payload(),NOW)
    assert row.state=="READY" and row.bid==Decimal(".5") and row.ask==Decimal(".6")
    assert row.midpoint==Decimal(".55") and abs(row.spread_bps-Decimal("1818.18181818"))<Decimal(".000001")
    with pytest.raises(WalletOperationError,match="identity"):
        parse_book(PAIR,payload(PAIR[::-1]),NOW)
    with pytest.raises(WalletOperationError):
        parse_book(PAIR,payload(bids=[level(1,0)]),NOW)


@pytest.mark.parametrize("bids,asks,state",[
    ([],[],"EMPTY"),([], [level(3,5)],"ONE_SIDED"),([level(2,1)],[level(1,1)],"CROSSED"),
])
def test_non_two_sided_books(bids,asks,state):
    row=parse_book(PAIR,payload(bids=bids,asks=asks),NOW)
    assert row.state==state and row.midpoint is None and row.spread_bps is None


def test_precise_prices_detect_cross_even_when_rounded_text_matches():
    row=parse_book(PAIR,payload(bids=[level(10000001,100000000)],asks=[level(1,10)]),NOW)
    assert row.state=="CROSSED"


def provider(calls,*,stale=False,wrong_network=False,fail_second=False):
    def get(url,**kwargs):
        params=kwargs.get("params") or {}
        calls.append((url,params))
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["mainnet" if wrong_network else "testnet"]})
        if url.endswith("/ledgers"):
            return Response({"_embedded":{"records":[{"sequence":100,"closed_at":(NOW-timedelta(seconds=121 if stale else 5)).isoformat()}]}})
        if url.endswith("/order_book"):
            assert params["limit"]==1
            if params.get("selling_asset_code")=="BTCLN":
                assert params["selling_asset_issuer"]==ISSUER and params["buying_asset_issuer"]==ISSUER2
                return Response(payload())
            if fail_second:
                return Response(payload())
            return Response(payload(PAIR[::-1]))
        raise AssertionError(url)
    return get


def test_sweep_exact_scope_and_isolated_failure():
    calls=[]
    result=scan_watchlist("testnet",[PAIR,PAIR[::-1]],getter=provider(calls,fail_second=True),now=lambda:NOW)
    assert result.ledger==100 and [r.state for r in result.rows]==["READY","UNAVAILABLE"]
    assert len(calls)==4 and all("tx" not in params for _,params in calls)


def test_invalid_network_stale_ledger_duplicate_and_bound():
    for options in [{"stale":True},{"wrong_network":True}]:
        with pytest.raises(WalletOperationError):
            scan_watchlist("testnet",[PAIR],getter=provider([],**options),now=lambda:NOW)
    for pairs in ([],[PAIR,PAIR],[PAIR]*(MAX_WATCH+1)):
        with pytest.raises(WalletOperationError):
            scan_watchlist("testnet",pairs,getter=provider([]),now=lambda:NOW)


def test_scan_budget_marks_unscanned():
    times=iter([0,0,46])
    result=scan_watchlist("testnet",[PAIR,PAIR[::-1]],getter=provider([]),now=lambda:NOW,clock=lambda:next(times))
    assert [r.state for r in result.rows]==["READY","NOT_SCANNED"]


@pytest.mark.parametrize("side",["buy","sell"])
def test_issued_issued_limit_xdr(side):
    def get(url,**kwargs):
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["testnet"]})
        if url.endswith("/"+ACCOUNT):
            return Response({"account_id":ACCOUNT,"sequence":"10","subentry_count":2,"num_sponsoring":0,"num_sponsored":0,
                "balances":[dict(identity(XLM),balance="100",selling_liabilities="0",buying_liabilities="0")]+
                [dict(identity(value),balance="100",selling_liabilities="0",buying_liabilities="0",limit="1000",is_authorized=True) for value in PAIR]})
        if url.endswith("/ledgers"):
            return Response({"_embedded":{"records":[{"closed_at":datetime.now(timezone.utc).isoformat(),"base_reserve_in_stroops":5000000,"base_fee_in_stroops":100}]}})
        raise AssertionError(url)
    prepared=prepare_limit("testnet",ACCOUNT,side,BTC,USD,"2","3",getter=get)
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES["testnet"])
    op=envelope.transaction.operations[0]
    assert (op.selling,op.buying)==(PAIR[::-1] if side=="buy" else PAIR)
    assert Decimal(op.amount)==2 and op.price.n==3 and op.price.d==1
    assert BTC in prepared.summary and USD in prepared.summary


def test_watchlist_custom_pair_persistence_and_chart_handoff(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
    from src.modules.frames.charts import Charts
    app=QApplication.instance() or QApplication([])
    settings=QSettings(str(tmp_path/"watch.ini"),QSettings.Format.IniFormat)
    bot=SimpleNamespace(server=object(),_create_trading_pairs=lambda:[(XLM,PAIR[0])])
    ctl=SimpleNamespace(bot=bot,network="testnet",account_id=ACCOUNT,offline=True)
    dialog=MarketWatchlistDialog(None,ctl,terminal_pairs(bot._create_trading_pairs()),settings=settings)
    assert not dialog.refresh.isEnabled()
    dialog.base.setText(BTC)
    dialog.quote.setText(USD)
    dialog._add_custom()
    assert PAIR in dialog.pairs
    assert dialog.table.rowCount()==3
    dialog.table.selectRow(2)
    assert "BTCLN/USDC"==dialog.table.item(2,0).text()
    assert ISSUER in dialog.table.item(2,0).toolTip()
    dialog._open()
    assert dialog.chosen_market==PAIR
    reopened=MarketWatchlistDialog(None,ctl,(),settings=settings)
    assert PAIR in reopened.pairs
    reopened.close()
    charts=Charts(None,ctl)
    charts.open_market(PAIR)
    assert charts.notebook.currentWidget().pair==PAIR
    assert charts.depth.pair_selector.currentData()==PAIR
    assert charts.assets_combobox1.currentData()==PAIR[0]
    assert charts.assets_combobox2.currentData()==PAIR[1]
    charts.close()


def test_watchlist_render_scope_and_staleness(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
    from stellarbot_app.market_watchlist import WatchReport
    app=QApplication.instance() or QApplication([])
    ctl=SimpleNamespace(bot=object(),network="testnet",account_id=ACCOUNT,offline=False)
    settings=QSettings(str(tmp_path/"watch.ini"),QSettings.Format.IniFormat)
    dialog=MarketWatchlistDialog(None,ctl,[PAIR],settings=settings)
    now=datetime.now(timezone.utc)
    report=WatchReport("testnet",100,now,(parse_book(PAIR,payload(),now),))
    dialog._complete((report,""),"")
    assert dialog.table.item(0,5).text()=="READY"
    dialog.sort.setCurrentIndex(1)
    old=now-timedelta(seconds=150)
    dialog._complete((WatchReport("testnet",100,old,(parse_book(PAIR,payload(),old),)),""),"")
    assert dialog.table.item(0,5).text()=="STALE" and dialog.table.item(0,1).text()=="—"
    ctl.account_id=ISSUER
    dialog._complete((report,""),"")
    assert dialog.table.rowCount()==0 and not dialog.refresh.isEnabled()
    dialog.close()


def test_shared_watchlist_decoder_handles_defaults_duplicates_and_malformed_values():
    catalog=terminal_pairs([(XLM,PAIR[0]),(XLM,PAIR[1])])
    assert load_watchlist(None,catalog)==list(catalog[:4])
    valid=list(pair_text(PAIR))
    assert load_watchlist(json.dumps([valid,valid]),catalog)==[PAIR]
    for bad in ([], "x"*2001, "{}", "[null]", json.dumps([valid]*9),
                json.dumps([[valid[0],valid[0]]]), json.dumps([["invalid",valid[1]]])):
        assert load_watchlist(bad,catalog)==[]
