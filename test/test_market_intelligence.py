import json
from datetime import datetime,timezone
from decimal import Decimal,localcontext
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from PySide6.QtWidgets import QApplication
from stellar_sdk import Keypair,Network

from stellarbot_app import market_intelligence as mi
from stellarbot_app.research import ResearchError
from stellarbot_app.market_watchlist import exact_pair
from test_market_data import Response,iso
from test_original_workspace import workspace

ISSUER=Keypair.from_raw_ed25519_public_key(bytes([2])*32).public_key
BASE="XLM"
QUOTE="USD:"+ISSUER
INTERVAL=3600
START=1767225600


def dataset(values):
    rows=[{"open_time":START+i*INTERVAL,"open":str(v),"high":str(v+1),
           "low":str(v-1),"close":str(v),"volume":"10"} for i,v in enumerate(values)]
    return json.dumps({"network":"testnet","base":{"code":"XLM","issuer":None},
        "quote":{"code":"USD","issuer":ISSUER},"interval_seconds":INTERVAL,
        "source":"controlled fixture","candles":rows}).encode()


def test_closed_candle_indicator_arithmetic_and_determinism():
    raw=dataset([10]*40)
    at=START+40*INTERVAL
    result=mi.technical_analysis(raw,at)
    values=dict(result.indicators)
    assert result.close==10 and result.close_at==at
    assert values["SMA 20"]==10 and values["EMA 12"]==10 and values["EMA 26"]==10
    assert values["RSI 14 (Wilder)"]==50 and values["MACD histogram"]==0
    assert abs(values["ATR 14 (Wilder)"]-2)<Decimal("1e-40")
    assert values["Bollinger upper (20, 2σ)"]==10 and values["Bollinger lower (20, 2σ)"]==10
    assert values["Base volume / prior 20 average"]==1
    assert not result.pivots
    with localcontext() as ctx:
        ctx.prec=6
        assert mi.technical_analysis(raw,at)==result


def test_confirmed_pivot_prefix_invariance_and_warmup():
    values=[10]*35+[11,12,17,13,12,11,12,15,12,10]
    first=mi.technical_analysis(dataset(values[:-1]),START+44*INTERVAL)
    second=mi.technical_analysis(dataset(values),START+45*INTERVAL)
    assert first.pivots
    assert tuple(p for p in second.pivots if p.confirmed_at<=first.close_at)==first.pivots
    assert all(p.confirmed_at==p.candle_open+3*INTERVAL for p in second.pivots)
    assert not any(p.candle_open>=second.close_at-2*INTERVAL for p in second.pivots)
    with pytest.raises(ResearchError,match="unfinished"):
        mi.technical_analysis(dataset(values),START+44*INTERVAL)
    with pytest.raises(ResearchError,match="35"):
        mi.technical_analysis(dataset(values[:20]),START+20*INTERVAL)


NOW=1768000000

class TradeProvider:
    def __init__(self,mutate=None,ledger=NOW-5):
        self.calls=[]
        self.mutate=mutate
        self.ledger=ledger

    def __call__(self,url,*,params,timeout,allow_redirects,stream):
        assert url.startswith("https://horizon-testnet.stellar.org/")
        assert timeout==(8,12) and not allow_redirects and stream
        self.calls.append((url,params))
        if url.endswith(".org/"):
            return Response({"network_passphrase":Network.TESTNET_NETWORK_PASSPHRASE,
                             "history_elder_ledger":1,"history_latest_ledger":20})
        if "/ledgers/" in url:
            seq=int(url.rsplit("/",1)[1])
            return Response({"sequence":seq,"closed_at":iso(NOW-10000 if seq==1 else self.ledger)})
        assert url.endswith("/trades")
        rows=[{"id":f"1234-{i}","ledger_close_time":iso(NOW-10-i),
               "base_asset_type":"native","counter_asset_type":"credit_alphanum4",
               "counter_asset_code":"USD","counter_asset_issuer":ISSUER,
               "base_amount":str(i+1),"counter_amount":str(2*(i+1)),"base_is_seller":side}
              for i,side in enumerate([True,False,None])]
        body={"_links":{"self":{"href":url+"?"+urlencode(params)+"&cursor="}},
              "_embedded":{"records":rows}}
        if self.mutate:
            self.mutate(body)
        return Response(body)


def test_exact_recent_trade_sample_attribution():
    provider=TradeProvider()
    report=mi.recent_trades("testnet",BASE,QUOTE,getter=provider,now=lambda:NOW)
    assert report.ledger==20 and report.observed_at==NOW
    assert [p.observed_price for p in report.trades]==[2,2,2]
    assert (report.base_seller_volume,report.counter_seller_volume,report.unclassified_volume)==(1,2,3)
    assert report.quote==("USD",ISSUER)
    params=next(p for u,p in provider.calls if u.endswith("/trades"))
    assert params["counter_asset_issuer"]==ISSUER and params["limit"]==100
    assert len(report.response_sha256)==64


@pytest.mark.parametrize("case",["wrong_issuer","duplicate","future","scope","invalid_amount","too_many","cursor"])
def test_bad_trade_evidence_fails_closed(case):
    def mutate(body):
        rows=body["_embedded"]["records"]
        if case=="wrong_issuer":
            rows[0]["counter_asset_issuer"]="wrong"
        elif case=="duplicate":
            rows[1]["id"]=rows[0]["id"]
        elif case=="future":
            rows[0]["ledger_close_time"]=iso(NOW+20)
        elif case=="scope":
            body["_links"]["self"]["href"]="https://example.org/trades"
        elif case=="cursor":
            body["_links"]["self"]["href"]+="&cursor=unexpected"
        elif case=="invalid_amount":
            rows[0]["counter_amount"]="NaN"
        else:
            rows.extend(rows*100)
    with pytest.raises(ResearchError):
        mi.recent_trades("testnet",BASE,QUOTE,getter=TradeProvider(mutate),now=lambda:NOW)


def test_stale_or_cancelled_trades_never_publish_evidence():
    with pytest.raises(ResearchError,match="stale"):
        mi.recent_trades("testnet",BASE,QUOTE,getter=TradeProvider(ledger=NOW-300),now=lambda:NOW)
    with pytest.raises(ResearchError,match="cancelled"):
        mi.recent_trades("testnet",BASE,QUOTE,getter=lambda *a,**k: pytest.fail("network after cancellation"),
                         cancelled=lambda:True)


def test_one_missing_candle_never_publishes_analysis():
    raw=json.loads(dataset([10]*40))
    del raw["candles"][4]
    with pytest.raises(ResearchError,match="Missing"):
        mi.technical_analysis(json.dumps(raw).encode(),START+40*INTERVAL)


def test_analysis_dialog_displays_evidence_and_blocks_wrong_scope(monkeypatch):
    from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
    from src.modules.frames.trading_analytics_analytics import TradingAnalysis
    from src.modules.frames.home import FRAME_MODULES
    app=QApplication.instance() or QApplication([])
    context=SimpleNamespace(bot=object(),network="testnet",account_id="account",offline=False)
    pair=exact_pair(BASE,QUOTE)
    dialog=MarketIntelligenceDialog(None,context,[pair])
    dialog.show()
    dialog.picker.setCurrentIndex(1)
    assert dialog.base.text()==BASE and dialog.quote.text()==QUOTE
    assert dialog.technical_button.isEnabled()
    report=mi.technical_analysis(dataset([10]*40),START+40*INTERVAL)
    dialog.scope=("technical",BASE,QUOTE,INTERVAL)
    dialog._complete((report,""),"")
    assert dialog.indicators.rowCount()==0
    assert "stale" in dialog.status.text()
    trades=mi.recent_trades("testnet",BASE,QUOTE,getter=TradeProvider(),now=lambda:NOW)
    dialog.scope=("trades",BASE,QUOTE,INTERVAL)
    dialog._complete((trades,""),"")
    assert dialog.trades.rowCount()==3
    assert "sample volume" in dialog.trade_info.text()
    dialog.quote.setText(BASE)
    assert dialog.trades.rowCount()==0
    context.bot=object()
    dialog._complete((trades,""),"")
    assert "changed" in dialog.status.text()
    dialog.close()
    assert dialog.cancelled.is_set()
    app.processEvents()
    assert len(FRAME_MODULES)==16


def test_original_analysis_frame_opens_intelligence_from_login(workspace,monkeypatch):
    from src.modules.frames.home import FRAME_MODULES
    from src.modules.frames.trading_analytics_analytics import TradingAnalysis
    from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
    from test_original_workspace import snapshot
    app,window=workspace
    window.open_account(snapshot())
    home=window.current_frame
    index=list(FRAME_MODULES).index("Analysis")
    home.tab_widget.setCurrentIndex(index)
    app.processEvents()
    frame=home.tab_widget.widget(index).findChild(TradingAnalysis)
    opened=[]
    def open_dialog(dialog):
        opened.append((dialog.network,dialog.technical_button.isEnabled(),dialog.picker.count()))
        dialog.reject()
        return 0
    monkeypatch.setattr(MarketIntelligenceDialog,"exec",open_dialog)
    frame.intelligence_button.click()
    assert opened and opened[0][0]=="testnet" and opened[0][1] is False
    assert opened[0][2]>1


def test_recent_trade_ledger_replica_catches_up_once():
    class Catchup(TradeProvider):
        def __init__(self):
            super().__init__(ledger=NOW-20)
            self.roots=0
        def __call__(self,url,**kwargs):
            if url.endswith(".org/"):
                self.roots+=1
                if self.roots==3:
                    self.ledger=NOW-5
            return super().__call__(url,**kwargs)
    p=Catchup()
    report=mi.recent_trades("testnet",BASE,QUOTE,getter=p,now=lambda:NOW)
    assert p.roots==3 and len(report.trades)==3
    assert report.ledger_closed_at==NOW-5
    with pytest.raises(ResearchError,match="not caught up"):
        mi.recent_trades("testnet",BASE,QUOTE,getter=TradeProvider(ledger=NOW-20),now=lambda:NOW)
