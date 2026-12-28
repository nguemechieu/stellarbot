from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
import json
import threading
import time

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication,QPushButton
from PySide6.QtCore import Qt
from stellar_sdk import Keypair

from src.modules.engine.workspace_records import WorkspaceRecords, embedded_records
from src.modules.engine.smart_bot import SmartBot
from src.modules.frames.legacy_app import StellarBot
from src.modules.frames.home import Home
from src.modules.frames.workspace_ui import LatestQuery
from src.modules.frames.liquidity_pool import proportional
from stellarbot_app.public_account import AccountSnapshot, Balance, ObservationError, fetch_account
from stellarbot_app.settings_manager import SettingsManager

A=Keypair.from_raw_ed25519_public_key(bytes([1])*32).public_key
I=Keypair.from_raw_ed25519_public_key(bytes([2])*32).public_key
B=Keypair.from_raw_ed25519_public_key(bytes([3])*32).public_key
POOL="a"*64
ASSET={"asset_type":"credit_alphanum4","asset_code":"TEST","asset_issuer":I}


def snapshot(account=A,network="testnet"):
    return AccountSnapshot(account,network,42,datetime.now(timezone.utc),
      (Balance("XLM","",Decimal("12"),None,"native",None,Decimal("0"),Decimal("1")),
       Balance("TEST",I,Decimal("2"),True,"credit_alphanum4",Decimal("1000")),
       Balance("Pool share",POOL,Decimal("2"),None,"liquidity_pool_shares")))


class Builder:
    def __init__(self,server,name): self.server,self.name=server,name
    def __getattr__(self,name):
        if name=="call": return lambda:self.server.rows[self.name]
        return lambda *args,**kwargs:self


class PublicFixture:
    def __init__(self):
        pool={"id":POOL,"total_shares":"10","reserves":[{"asset":"native","amount":"20"},
                    {"asset":"TEST:"+I,"amount":"50"}]}
        payloads={
            "transactions":[{"hash":"tx-1","successful":True,"ledger":42}],
            "payments":[{"id":"payment-1","from":A,"to":B,"amount":"2",**ASSET}],
            "effects":[{"id":"effect-1","type":"trade","account":A}],
            "offers":[{"id":"offer-1","selling":{"asset_type":"native"},"buying":ASSET,"amount":"3","price":"2"}],
            "trades":[{"id":"trade-1","base_account":A,"base_asset_type":"native","base_amount":"4","counter_asset_type":"credit_alphanum4","counter_asset_code":"TEST","counter_asset_issuer":I,"counter_amount":"2"}],
            "ledgers":[{"sequence":42,"closed_at":"2026-12-28T02:00:00Z"}],
            "assets":[dict(ASSET,amount="100")],
        }
        self.rows={k:{"_embedded":{"records":v}} for k,v in payloads.items()}
        self.rows["liquidity_pools"]=pool
        self.rows["orderbook"]={"base":{"asset_type":"native"},"counter":ASSET,
          "bids":[{"price":"1.2","amount":"2"},{"price":"1.1","amount":"3"}],
          "asks":[{"price":"1.3","amount":"2"}]}
    def __getattr__(self,name):
        if name.startswith(("submit","post")):
            pytest.fail("Unexpected financial submission")
        return lambda *args,**kwargs: Builder(self,name)


def pump(app,condition):
    end=time.monotonic()+5
    while not condition() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.01)
    assert condition()


@pytest.fixture
def modern(monkeypatch,tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.setattr(SettingsManager,"SETTINGS_FILE",tmp_path/"settings.json")
    app=QApplication.instance() or QApplication([])
    server=PublicFixture()
    w=StellarBot(fetch=snapshot,bot_factory=lambda c,**kw:SmartBot(c,server=server,**kw),offline=True)
    w.open_account(snapshot())
    w.bot.refresh_public_records()
    w.bot._refresh_thread.join(3)
    assert not w.bot._refresh_thread.is_alive()
    yield app,w
    w.close()
    app.processEvents()


def open_page(app,w,name):
    home=w.current_frame
    index=list(home.tab_frames).index(name)
    home.navigation.setCurrentItem(home.nav_items[index])
    app.processEvents()
    return home.tab_widget.widget(index).layout().itemAt(0).widget()


def test_evidence_state_never_confuses_failure_and_empty():
    r=WorkspaceRecords()
    assert r.get("x").state=="idle"
    r.ready("x",[{"amount":"12"}])
    r.loading("x")
    assert r.get("x").rows[0]["amount"]=="12"
    r.unavailable("x")
    obs=r.get("x")
    assert obs.state=="unavailable" and obs.rows
    obs.rows[0]["amount"]="mutated"
    assert r.get("x").rows[0]["amount"]=="12"
    r.ready("x",[])
    assert r.get("x").state=="ready" and r.get("x").rows==()
    with pytest.raises(ValueError): embedded_records({})
    with pytest.raises(ValueError): embedded_records({"_embedded":{"records":[None]}})


def test_existing_tabs_show_real_fixture_records_and_no_examples(modern):
    app,w=modern
    for name in ("Account Assets","Market Assets","Offers","Effects","Transactions","History","Liquidity Pool","Payments","Ledger"):
        page=open_page(app,w,name)
        assert page.table.rowCount()>=1,name
        assert page.bot is w.bot
        text=" ".join(page.table.item(i,j).text() for i in range(page.table.rowCount()) for j in range(page.table.columnCount()))
        assert "12345" not in text and "EUR/USD" not in text
    liquidity=w.bot.records.get("liquidity").rows[0]
    assert proportional(liquidity,0)=="4.0000000"
    assert proportional(liquidity,1)=="10.0000000"
    analysis=open_page(app,w,"Analysis")
    assert analysis.table.rowCount()==0
    assert analysis.status_label.text().startswith("Awaiting")


def test_asset_filter_details_sort_and_copy(modern):
    app,w=modern
    page=open_page(app,w,"Account Assets")
    page.sort_by_column(1,Qt.AscendingOrder)
    page.table.selectRow(0)
    assert page.selected_record()["balance"]=="2"
    page.copy_selected()
    assert json.loads(QApplication.clipboard().text())["balance"]=="2"
    page.filter.setText("XLM")
    assert page.table.rowCount()==1
    assert page.table.item(0,0).text()=="XLM"


def test_risk_controls_validate_and_feed_existing_research(modern):
    app,w=modern
    risk=open_page(app,w,"Risk Management")
    risk.fields["max_exposure"].setText("2")
    risk.save_button.click()
    assert risk.status.property("state")=="unavailable"
    risk.fields["max_exposure"].setText("0.4")
    risk.save_button.click()
    assert w.research_config.max_exposure=="0.4"
    w.open_research()
    assert w.research_window.fields["max_exposure"].text()=="0.4"


def test_payment_review_and_receive_are_safe(modern):
    app,w=modern
    payment=open_page(app,w,"Transactions")
    payment.destination_entry.setText(B)
    payment.amount_entry.setText("500")
    payment.withdraw_button.click()
    assert "exceeds" in payment.review_status.text()
    payment.amount_entry.setText("2")
    payment.withdraw_button.click()
    assert "no transaction prepared or sent" in payment.review_status.text()
    assert not payment.submit_button.isEnabled()
    payment.deposit_button.click()
    assert QApplication.clipboard().text()==A


def test_orderbook_and_derived_charts_share_exact_market(modern):
    app,w=modern
    order=open_page(app,w,"OrderBook")
    # The production offline guard must prevent all network reads. This test
    # explicitly activates the injected in-memory provider for the book only.
    assert order.bids_table.rowCount()==0
    assert "Offline" in order.status_label.text()
    w.offline=False
    try:
        order._fetch_orderbook()
        pump(app,lambda:order.bids_table.rowCount()==2)
        assert "Best bid 1.2" in order.bid_label.text()
        assert "Best ask 1.3" in order.ask_label.text()
    finally:
        # Keep every real historical data request disabled during this test.
        w.offline=True
    charts=open_page(app,w,"DexCharting")
    candle=charts.notebook.widget(0).chart_widget
    candles=[dict(open_time=1798243200+i*3600,open=str(1+i/10),high=str(1.2+i/10),
          low=str(.9+i/10),close=str(1.1+i/10),volume="5") for i in range(48)]
    result=SimpleNamespace(dataset=json.dumps({"candles":candles,"interval_seconds":3600}).encode())
    candle._complete(result,"")
    for kind in ("bar","line","heikin-ashi","renko"):
        charts.update_chart_type(kind)
        charts.add_chart()
        tab=charts.notebook.currentWidget()
        assert tab.kind==kind and tab.chart_widget.canvas.rows
    assert charts.notebook.count()==5
    charts.add_chart()
    assert charts.notebook.count()==5


def test_latest_query_rejects_old_result(modern):
    app,w=modern
    q=LatestQuery(w)
    results=[]
    release=threading.Event()
    q.ready.connect(lambda value,error:results.append(value))
    q.submit(lambda:(release.wait(2),"old")[1])
    q.submit(lambda:"new")
    release.set()
    pump(app,lambda:len(results)==1)
    assert results==["new"]


def test_logout_detaches_bot_and_closes_public_refresh(modern):
    app,w=modern
    old=w.bot
    button=next(b for b in w.current_frame.findChildren(QPushButton) if b.text()=="Log out")
    button.click()
    assert old._session_closed.is_set()
    assert w.bot is None and w.network is None


def test_public_snapshot_preserves_validated_decimal_liabilities():
    record={"account_id":A,"last_modified_ledger":42,"balances":[
        {"asset_type":"native","balance":"12","selling_liabilities":"1.1234567","buying_liabilities":"0"},
        dict(ASSET,balance="2",limit="10",is_authorized=True)]}
    def get(*a,**k): return SimpleNamespace(status_code=200,json=lambda:record)
    s=fetch_account(A,"testnet",get=get)
    assert s.balances[0].selling_liabilities==Decimal("1.1234567")
    assert s.balances[1].limit==Decimal("10")
    record["balances"][0]["selling_liabilities"]="-1"
    with pytest.raises(ObservationError): fetch_account(A,"testnet",get=get)

