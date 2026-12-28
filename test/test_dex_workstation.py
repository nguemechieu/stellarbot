from datetime import datetime, timezone
import json
from PySide6.QtCore import QSettings
from decimal import Decimal
from types import SimpleNamespace

from PySide6.QtWidgets import QDialog
from stellar_sdk import Asset
from stellarbot_app.market_intelligence import TradePrint, TradeSample
from stellarbot_app.market_labels import pair_key
from stellarbot_app.market_watchlist import pair_text
from src.modules.frames.dex_terminal_panels import RecentTrades
from test_modern_workspace import modern, open_page, pump, I, B


def test_terminal_layout_and_exact_pair_review(modern, monkeypatch, tmp_path):
    app, window=modern
    view=open_page(app,window,"DexCharting")
    view.resize(1400,900)
    assert view.splitter.count()==4
    first=view.notebook.currentWidget().pair
    assert view.ticket.pair==first==view.depth.pair_selector.currentData()
    assert view.recent.pair==first
    assert view.markets.markets.count()>0
    assert view.activity.count()==4
    assert not view.ticket.review.isEnabled()
    view.ticket.quantity.setText("2")
    view.ticket.price.setText("1.5")
    assert "3.0" in view.ticket.estimate.text() or "3 " in view.ticket.estimate.text()
    assert not view.ticket.review.isEnabled()
    calls=[]
    class Review(QDialog):
        def __init__(self,parent,controller,kind,**kwargs):
            super().__init__(parent)
            calls.append((controller,kind,kwargs))
        def exec(self):
            return QDialog.Rejected
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.WalletOperationDialog",Review)
    # Only handoff to the injected dialog; no network request or signing.
    window.offline=False
    try:
        view.ticket.set_side("sell")
        view.ticket.open_review()
        assert calls==[(window,"sell",dict(first=pair_text(first)[0],second=pair_text(first)[1],quantity="2",limit_price="1.5"))]
        assert "Observed balance" in view.ticket.balance.text()
    finally:
        window.offline=True
    other=(Asset.native(),Asset("TEST",B))
    view.open_market(other)
    assert view.ticket.pair==other==view.recent.pair
    assert view.depth.pair_selector.currentData()==other
    assert not view.ticket.quantity.text() and not view.ticket.price.text()
    assert B in view.ticket.identity.toolTip()
    assert not view.ticket.review.isEnabled()
    view.update_chart_type("line")
    view.add_chart()
    assert view.notebook.currentWidget().kind=="line"
    assert view.ticket.pair==other
    view._reverse()
    assert view.ticket.pair==tuple(reversed(other))
    view.activity.setCurrentIndex(1)
    assert view.activity.widget(1).layout().count()==1
    view.activity.setCurrentIndex(2)
    assert view.activity.widget(2).layout().count()==1
    view.activity.setCurrentIndex(3)
    assert view.activity.widget(3).layout().count()==1
    view.markets.settings=QSettings(str(tmp_path/"watch.ini"),QSettings.IniFormat)
    view.markets.settings.setValue(view.markets.storage,json.dumps([pair_text(other)]))
    view.markets.settings.sync()
    view.markets.mode.setCurrentIndex(1)
    assert view.markets.markets.count()==1
    view.markets.search.setText(B)
    assert view.markets.markets.count()>=1
    assert all(B in view.markets.markets.item(i).toolTip() for i in range(view.markets.markets.count()))


def test_book_price_selection_is_explicit_and_scope_bound(modern):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.offline=False
    try:
        view.depth._fetch_orderbook()
        pump(app,lambda:view.depth.bids_table.rowCount()==2)
        assert view.ticket.price.text()==""
        view.depth._select_price(view.depth.bids_table,0)
        assert view.ticket.price.text()=="1.2"
        old=view.ticket.pair
        view.ticket.use_price((old[1],old[0]),"9")
        assert view.ticket.price.text()=="1.2"
        view.depth.observed_at=datetime(2000,1,1,tzinfo=timezone.utc)
        view.ticket.price.clear()
        view.depth._select_price(view.depth.bids_table,0)
        assert not view.ticket.price.text()
    finally:
        window.offline=True


def test_recent_trades_scope_and_stale_evidence(modern):
    app,window=modern
    now=int(datetime.now(timezone.utc).timestamp())
    pair=(Asset.native(),Asset("TEST",I))
    other=(Asset.native(),Asset("TEST",B))
    reads=[]
    def reader(network,base,quote,limit):
        reads.append((network,base,quote,limit))
        return TradeSample(network,("XLM",None),("TEST",I),now,42,now,
            (TradePrint("1-1",now,Decimal("4"),Decimal("2"),Decimal(".5"),"base seller"),),
            Decimal("4"),Decimal(0),Decimal(0),"a"*64)
    tape=RecentTrades(None,window,reader=reader)
    tape.set_market(pair)
    tape.read()
    assert not reads and tape.table.rowCount()==0
    window.offline=False
    try:
        tape.read()
        pump(app,lambda:tape.table.rowCount()==1)
        assert reads==[("testnet",*pair_text(pair),30)]
        assert "provider side" in tape.status.text()
        result=reader("testnet",*pair_text(pair),30)
        tape.set_market(other)
        tape.complete(result,"")
        assert tape.table.rowCount()==0 and "unavailable" in tape.status.text()
        tape.set_market(pair)
        tape.complete(SimpleNamespace(**{**result.__dict__,"observed_at":now-121}),"")
        assert tape.table.rowCount()==0 and "stale" in tape.status.text()
    finally:
        window.offline=True
        tape.close()


def test_compact_terminal_preserves_ticket_and_chart(modern):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.resize(1280,800)
    window.show()
    view.resize(1000,660)
    app.processEvents()
    def controls_fit():
        return (view.scroll.verticalScrollBar().maximum()>0
                and all(control.height()>=control.minimumSizeHint().height()
                        and control.height()>=control.minimumHeight()
                        for control in (view.ticket.buy,view.ticket.sell,view.ticket.quantity,view.ticket.price,view.ticket.review))
                and view.ticket.rect().contains(view.ticket.review.geometry()))
    pump(app,controls_fit)
    # Exercise more demanding native font metrics and ensure the review action
    # remains visible and fully reachable rather than merely making a test pass.
    font=view.ticket.review.font()
    font.setPointSize(max(font.pointSize(),19))
    view.ticket.review.setFont(font)
    view.ticket.set_side("sell")
    window.resize(960,620)
    view.resize(700,500)
    pump(app,controls_fit)
    view.scroll.ensureWidgetVisible(view.ticket.review)
    pump(app,lambda: view.scroll.viewport().rect().contains(
        view.ticket.review.geometry().translated(view.ticket.mapTo(view.scroll.viewport(),view.ticket.rect().topLeft()))))
    assert view.ticket.review.text()=="Review limit sell…"
    assert not view.ticket.review.isEnabled()  # offline remains fail-closed
    assert not view.ticket.isHidden()
    assert not view.notebook.isHidden()
    view.ticket_toggle.click()
    assert view.ticket.isHidden()
    view.ticket_toggle.click()
    assert not view.ticket.isHidden()
    view.dock_toggle.click()
    assert view.activity.isHidden()
    view.dock_toggle.click()
    assert not view.activity.isHidden()
