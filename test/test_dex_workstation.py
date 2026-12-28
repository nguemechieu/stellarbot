from datetime import datetime, timezone
import json
import pytest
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


@pytest.fixture(autouse=True)
def offline_book_fallback(monkeypatch):
    """The synthetic SDK fixture must never fall through to real Horizon."""
    from src.modules.frames import orderbook_frame
    from stellarbot_app.market_watchlist import read_depth_with_fallback
    from stellarbot_app.wallet_operations import WalletOperationError

    def no_network(*args,**kwargs):
        raise WalletOperationError("Synthetic direct provider unavailable")

    monkeypatch.setattr(orderbook_frame,"read_depth_with_fallback",
        lambda network,pair,sdk_read:read_depth_with_fallback(
            network,pair,sdk_read,getter=no_network))


def test_terminal_layout_and_exact_pair_placement(modern, monkeypatch, tmp_path):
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
    monkeypatch.setattr(view.ticket.runner,"start",lambda **kw:(calls.append(kw),True)[1])
    # Only pass immutable clicked terms to the runner; no network or signing.
    window.offline=False
    monkeypatch.setattr(window,"signing_session",SimpleNamespace(permits=lambda *_:True,permits_manual_order=lambda *_:True))
    try:
        view.ticket.set_side("sell")
        view.ticket.review.click()
        assert calls==[{"terms":("sell",*pair_text(first),"2","1.5")}]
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
                and view.ticket.rect().contains(view.ticket.review.geometry())
                and view.ticket.balance.height()>=view.ticket.balance.heightForWidth(view.ticket.balance.width()))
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
    assert view.ticket.review.text()=="Place limit sell"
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


def test_wallet_balances_visible_independent_of_side_and_issuer(modern):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.offline=False
    try:
        rows=[
            {"asset_type":"native","balance":"42.0000000"},
            {"asset_type":"credit_alphanum4","asset_code":"USDC","asset_issuer":I,
             "is_authorized":True,"balance":"12.3456789"},
            {"asset_type":"credit_alphanum4","asset_code":"USDC","asset_issuer":B,
             "is_authorized":False,"balance":"7.0000000"},
        ]
        window.bot.records.ready("balances",rows)
        view.wallet_balances.refresh()
        assert "42.0000000" in view.wallet_balances.xlm.text()
        entries=[(view.wallet_balances.usdc.itemText(i),view.wallet_balances.usdc.itemData(i))
                 for i in range(view.wallet_balances.usdc.count())]
        assert len(entries)==2
        assert any("12.3456789" in text and exact=="USDC:"+I for text,exact in entries)
        assert any("7.0000000" in text and "restricted" in text and exact=="USDC:"+B for text,exact in entries)
        pair=(Asset.native(),Asset("USDC",I))
        window.offline=True
        view.open_market(pair)
        window.offline=False
        for side in ("buy","sell"):
            view.ticket.set_side(side)
            assert "12.3456789" in view.ticket.balance.text()
            assert "42.0000000" in view.ticket.balance.text()
            assert "7.0000000" not in view.ticket.balance.text()
        view._preset("chart")
        assert view.ticket.isHidden() and view.markets.isHidden()
        assert not view.wallet_balances.isHidden()
        view._show_wallet_assets()
        assert view.activity.tabText(view.activity.currentIndex())=="Wallet assets"
        assert not view.activity.isHidden()
        view._preset("desk")
        assert not view.ticket.isHidden() and not view.markets.isHidden() and not view.depth.isHidden()
        window.bot.records.unavailable("balances")
        view.wallet_balances.refresh()
        view.ticket.refresh_ticket()
        assert "12.3456789" not in view.ticket.balance.text()
        assert "Unavailable" in view.wallet_balances.usdc.currentText()
        assert "42.0000000" not in view.wallet_balances.xlm.text()
        window.bot.records.ready("balances",[rows[0]])
        view.wallet_balances.refresh()
        assert "No trustline" in view.wallet_balances.usdc.currentText()
    finally:
        window.offline=True


def test_wallet_catalog_reloads_without_mutating_active_ticket(modern):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    original=view.ticket.pair
    view.ticket.quantity.setText("2")
    view.ticket.price.setText("1.5")
    new=(Asset.native(), Asset("USDC",I))
    window.bot._create_trading_pairs=lambda:[original,new]
    # A visible desk picks up newly-authorized trustlines.
    window.show()
    view.show()
    app.processEvents()
    view._refresh_catalog()
    assert new in view._pairs
    assert view.ticket.pair==original
    assert view.ticket.quantity.text()=="2" and view.ticket.price.text()=="1.5"


def test_wallet_balance_scope_and_stale_zero_distinction(modern):
    from src.modules.frames.dex_terminal_panels import current_balances, balance_display
    from src.modules.engine.workspace_records import RecordObservation
    app,window=modern
    bot=window.bot
    scope=(window.network,window.account_id)
    window.offline=False
    try:
        row={"asset_type":"native","balance":"0.0000000"}
        bot.records.ready("balances",[row])
        assert balance_display(current_balances(window,bot,scope)[0],"XLM")=="0.0000000"
        assert current_balances(window,bot,("mainnet",window.account_id))[0] is None
        bot.records._values["balances"]=RecordObservation("ready",(row,),datetime(2000,1,1,tzinfo=timezone.utc))
        assert current_balances(window,bot,scope)[0] is None
        assert balance_display(None,"XLM")=="Unavailable"
        assert balance_display([row,row],"XLM")=="Unavailable"
    finally:
        window.offline=True


def test_precise_small_price_book_and_stale_display(modern):
    from fractions import Fraction
    from src.modules.frames.orderbook_frame import levels,ticket_price
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.offline=False
    try:
        payload={"base":{"asset_type":"native"},
            "counter":{"asset_type":"credit_alphanum4","asset_code":"TEST","asset_issuer":I},
            "bids":[{"price":"0.0000000","price_r":{"n":1,"d":2000000000},"amount":"0.001"},
                    {"price":"0.0000000","price_r":{"n":1,"d":2100000000},"amount":"0.002"}],
            "asks":[{"price":"0.0000001","price_r":{"n":1,"d":10000000},"amount":"5"}]}
        assert levels(payload,"bids")[0][0]==Fraction(1,2000000000)
        window.bot.server.rows["orderbook"]=payload
        view.depth._fetch_orderbook(replace=True)
        pump(app,lambda:view.depth.bids_table.rowCount()==2)
        assert view.depth.bids_table.item(0,0).text()!="0.0000000"
        view.depth._select_price(view.depth.bids_table,0)
        assert view.ticket.price.text()=="0.0000000005"
        assert ticket_price(Fraction(1,3)) is None
        view.ticket.price.clear()
        view.depth._complete(None,"Provider unavailable")
        assert view.depth.bids_table.rowCount()==2
        assert "previous" in view.depth.status_label.text() or "last observed" in view.depth.status_label.text()
        view.depth._select_price(view.depth.bids_table,0)
        assert not view.ticket.price.text()
    finally:
        window.offline=True


def test_activity_tabs_remain_visible_in_compact_window_and_focus(modern):
    from PySide6.QtWidgets import QScrollArea
    from src.modules.frames.order_history import OrdersHistory
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.resize(960,620)
    window.show()
    app.processEvents()
    assert not view.depth.isHidden()  # narrow layout no longer silently hides book
    bar=view.activity.tabBar()
    pump(app,lambda: bar.isVisible() and view.rect().contains(
        bar.rect().translated(bar.mapTo(view,bar.rect().topLeft()))))
    view.activity.setCurrentIndex(2)
    page=view.activity.widget(2)
    frame=page.findChild(OrdersHistory)
    assert frame is not None and frame.table.rowCount()>=1
    assert page.findChild(QScrollArea) is not None
    view.activity_preset.click()
    pump(app,lambda:view.scroll.isHidden() and view.activity.isVisible())
    assert view.activity.tabText(view.activity.currentIndex())=="My trade history"
    pump(app,lambda:frame.table.viewport().height()>=frame.table.rowHeight(0))
    assert view.rect().contains(bar.rect().translated(bar.mapTo(view,bar.rect().topLeft())))
    view.flow_preset.click()
    pump(app,lambda: not view.scroll.isHidden() and not view.depth.isHidden() and view.notebook.isHidden())
    view.desk_preset.click()
    assert not view.notebook.isHidden() and not view.depth.isHidden()


def test_orderbook_rejects_conflicting_or_excessive_price_evidence():
    import pytest
    from src.modules.frames.orderbook_frame import levels
    for row in (
        {"price":"0.5","price_r":{"n":1,"d":3},"amount":"1"},
        {"price":"1e99999999","amount":"1"},
        {"price":"0.1","price_r":{"n":1,"d":0},"amount":"1"},
    ):
        with pytest.raises(ValueError):
            levels({"bids":[row]},"bids")


def test_desk_market_flow_bot_status_and_panel_keyboard(modern,monkeypatch):
    from PySide6.QtCore import Qt
    from fractions import Fraction
    from src.modules.frames.dex_appearance import dex_color
    from stellarbot_app.workspace_preferences import WorkspacePreferences
    app,window=modern
    window.apply_appearance("light")
    view=open_page(app,window,"DexCharting")
    assert "background:#FFFFFF" in view.styleSheet()
    assert "background:#147961; color:#FFFFFF" in view.ticket.styleSheet()
    assert "background:#F7FAFD" in view.depth.bids_table.styleSheet()
    view.depth._populate_table(view.depth.bids_table,[(Fraction("1.2"),Decimal("3"))],is_bid=True)
    assert view.depth.bids_table.item(0,0).textAlignment() & Qt.AlignmentFlag.AlignRight
    assert view.depth.bids_table.item(0,0).foreground().color().name().upper()==dex_color(window,"#69E8D1")
    window.resize(1440,900)
    window.show()
    app.processEvents()
    assert view.market_flow.widget(0) is view.depth
    assert view.market_flow.widget(1) is view.recent
    assert view.activity.widget(0) is view.bot_activity
    window.server_msg.update(status="RUNNING",message="Research signal HOLD",error="")
    view.bot_activity.refresh()
    assert view.bot_activity.state.text()=="RUNNING"
    assert view.bot_activity.message.text()=="Research signal HOLD"
    assert not view.bot_activity.stop.isEnabled()
    view._focus_flow(1)
    assert view.market_flow.currentIndex()==1
    assert WorkspacePreferences.from_controller(window).get("market_flow_tab")==1
    view._preset("activity")
    view._focus_markets()
    assert view.scroll.isVisible() and view.markets.isVisible()
    assert view._panel_actions["markets"].isChecked()
    view._panel_actions["markets"].trigger()
    assert view.markets.isHidden()
    view._panel_actions["markets"].trigger()
    assert not view.markets.isHidden()
    view._focus_flow(1)
    window.show_frame("Preferences")
    window.show_frame("Home")
    restored=window.current_frame.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert restored.market_flow.currentIndex()==1
    assert not restored.ticket.quantity.text()
    assert not restored.ticket.review.isEnabled()
    assert window.signing_session is None
    restored._preset("activity")
    restored._panel_actions["activity"].trigger()
    assert not restored.scroll.isHidden()


def test_floating_non_execution_panels_preserve_scope_redock_and_geometry(modern):
    from PySide6.QtCore import QRect
    from stellarbot_app.workspace_preferences import WorkspacePreferences
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.resize(1600,1000)
    window.show()
    app.processEvents()
    original=view.ticket
    prefs=WorkspacePreferences.from_controller(window)
    assert prefs.set("float_markets_geometry",[-30000,-30000,500,600])
    view._toggle_floating("markets")
    dialog,widget,_,_,_=view._floating["markets"]
    assert widget is view.markets and widget.window() is dialog
    assert dialog.screen().availableGeometry().contains(dialog.geometry())
    assert view.ticket is original and not view.ticket.review.isEnabled()
    view._toggle_floating("depth")
    assert view.market_flow.window() is view._floating["depth"][0]
    assert view.recent.parentWidget() is not None and view.depth.parentWidget() is not None
    assert view.splitter.count()==4
    dialog.close()
    app.processEvents()
    assert "markets" not in view._floating
    assert view.splitter.indexOf(view.markets)==0
    assert prefs.get("float_markets_geometry")
    view._preset("desk")
    assert not view._floating
    assert view.splitter.indexOf(view.market_flow)==2
    view._toggle_floating("markets")
    view._toggle_floating("depth")
    depth_dialog=view._floating["depth"][0]
    window.show_frame("Preferences")
    app.processEvents()
    from shiboken6 import isValid
    assert not isValid(depth_dialog) or not depth_dialog.isVisible()
    # Reopening creates/restores a single desk, with safe docked defaults.
    window.show_frame("Home")
    restored=window.current_frame.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert not restored._floating
    assert restored.splitter.indexOf(restored.markets)==0
    assert restored.splitter.indexOf(restored.market_flow)==2
    assert restored.ticket is not original and not restored.ticket.review.isEnabled()


def test_all_desk_panels_can_float_without_copied_sessions(modern,monkeypatch):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.resize(1440,900)
    window.show()
    app.processEvents()
    view._preset("desk")
    ticket=view.ticket
    pair=ticket.pair
    runner=ticket.runner
    ticket.quantity.setText("2")
    ticket.price.setText("1.5")
    original_activity=view.activity
    original_chart=view.notebook.currentWidget().chart_widget
    for name,widget in (("notebook",view.notebook),("ticket",ticket),("activity",original_activity),
                        ("markets",view.markets),("depth",view.market_flow)):
        view._float_actions[name][0].trigger()
        dialog,actual,_,_,_=view._floating[name]
        assert actual is widget and widget.window() is dialog
        assert dialog.panel_scroll.widget() is widget
        assert view._float_actions[name][0].text().startswith("Dock ")
        assert view._panel_actions[name].isChecked()
    app.processEvents()
    assert view.notebook.currentWidget().chart_widget is original_chart
    assert view.ticket.runner is runner and view.ticket.pair==pair
    assert ticket.quantity.text()=="2" and ticket.price.text()=="1.5"
    assert not ticket.review.isEnabled()  # floating never grants signing authority
    calls=[]
    monkeypatch.setattr(runner,"start",lambda **kw:(calls.append(kw),True)[1])
    window.offline=False
    monkeypatch.setattr(window,"signing_session",SimpleNamespace(permits=lambda *_:True,permits_manual_order=lambda *_:True))
    try:
        ticket.set_side("sell")
        ticket.review.click()
        assert calls==[{"terms":("sell",*pair_text(pair),"2","1.5")}]
    finally:
        window.offline=True
    activity_dialog=view._floating["activity"][0]
    view.activity.setCurrentIndex(2)
    assert view.activity.widget(2).layout().count()==1
    activity_dialog.close()
    app.processEvents()
    assert view.dock.indexOf(original_activity)==1
    view._preset("desk")
    assert not view._floating
    assert view.splitter.indexOf(ticket)==3
    assert view.ticket.runner is runner
    assert view.ticket.quantity.text()=="2"
    # Account workspace navigation retires every native child window.
    view._toggle_floating("ticket")
    view._toggle_floating("notebook")
    view._toggle_floating("activity")
    dialogs=[entry[0] for entry in view._floating.values()]
    window.show_frame("Preferences")
    app.processEvents()
    from shiboken6 import isValid
    assert all(not isValid(d) or not d.isVisible() for d in dialogs)


def test_chart_tabs_can_reorder_and_individually_detach(modern):
    from stellarbot_app.workspace_preferences import WorkspacePreferences
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.show()
    view._preset("desk")
    app.processEvents()
    first=view.notebook.currentWidget()
    view.open_market((Asset.native(),Asset("TEST",B)))
    second=view.notebook.currentWidget()
    assert first is not second
    original_pair=view.ticket.pair
    view.ticket.quantity.setText("2")
    chart=first.chart_widget
    view._toggle_chart_window(first)
    dialog,area,_=view._floating_charts[first]
    assert area.widget() is chart and chart.window() is dialog
    # A secondary chart never silently redirects a prepared ticket.
    assert view.ticket.pair==original_pair and view.ticket.quantity.text()=="2"
    view._toggle_chart_window(second)
    assert len(view._floating_charts)==2
    view._select_floating_market(first)
    assert view.ticket.pair==first.pair and not view.ticket.quantity.text()
    # Dragging tabs changes only deck order, including detached chart placeholders.
    view.notebook.tabBar().moveTab(view.notebook.indexOf(first),1)
    assert view.notebook.widget(1) is first
    prefs=WorkspacePreferences.from_controller(window)
    assert prefs.get("charts")[1]["pair"]==list(pair_text(first.pair))
    dialog.close()
    app.processEvents()
    assert first not in view._floating_charts and chart.parentWidget() is first
    view.remove_chart_index(view.notebook.indexOf(second))
    assert second not in view._floating_charts
    assert view.notebook.count()==1
    assert prefs.get("float_chart_geometry")
    view._toggle_active_chart()
    child=view._floating_charts[first][0]
    window.show_frame("Preferences")
    app.processEvents()
    from shiboken6 import isValid
    assert not isValid(child) or not child.isVisible()


def test_docked_panel_order_persists_and_reset_restores_defaults(modern):
    from stellarbot_app.workspace_preferences import WorkspacePreferences
    app,window=modern
    view=open_page(app,window,"DexCharting")
    window.show()
    view._preset("desk")
    view._move_actions["ticket",-1].trigger()
    view._move_actions["ticket",-1].trigger()
    expected=["markets","ticket","notebook","depth"]
    assert view._panel_order()==expected
    assert WorkspacePreferences.from_controller(window).get("desk_panel_order")==expected
    initial=view.ticket
    view._toggle_floating("ticket")
    assert not view._move_actions["notebook",1].isEnabled()
    view._dock_panel("ticket")
    assert view._panel_order()==expected and initial is view.ticket
    window.show_frame("Preferences")
    window.show_frame("Home")
    restored=window.current_frame.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert restored._panel_order()==expected
    restored._preset("chart")
    restored._preset("desk")
    assert restored._panel_order()==expected
    restored._reset_panel_layout()
    assert restored._panel_order()==["markets","notebook","depth","ticket"]



def test_dragged_derived_chart_before_source_restores_exact_order(modern):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    source=view.notebook.currentWidget()
    view.update_chart_type("line")
    view.add_chart()
    derived=view.notebook.currentWidget()
    assert derived.kind=="line" and source.kind=="candle"
    view.notebook.tabBar().moveTab(view.notebook.indexOf(derived),0)
    selected=source.pair
    window.show_frame("Preferences")
    window.show_frame("Home")
    restored=window.current_frame.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert [restored.notebook.widget(i).kind for i in range(restored.notebook.count())]==["line","candle"]
    assert restored.notebook.currentWidget().kind=="line"
    assert restored.ticket.pair==selected
