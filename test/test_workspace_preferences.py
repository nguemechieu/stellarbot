import json
import pytest
from PySide6.QtCore import QSettings
from stellar_sdk import Asset, Keypair

from stellarbot_app.workspace_preferences import WorkspacePreferences
from stellarbot_app.research import ResearchConfig
from stellarbot_app.settings_manager import SettingsManager
from stellarbot_app.market_watchlist import pair_text
from src.modules.frames.home import Home
from test_original_workspace import workspace,snapshot,pump,ACCOUNT,ISSUER
from test_modern_workspace import modern,open_page,B


def test_preferences_validate_and_isolate_wallet_network(tmp_path):
    settings=QSettings(str(tmp_path/"preferences.ini"),QSettings.IniFormat)
    p=WorkspacePreferences("mainnet",ACCOUNT,settings=settings)
    pair=["XLM","TEST:"+ISSUER]
    assert p.set("workspace","DexCharting")
    assert p.set("desk_selection",pair)
    assert p.set("desk_panel_order",["ticket","notebook","markets","depth"])
    assert not p.set("desk_panel_order",["ticket","ticket","markets","depth"])
    assert p.set("float_chart_geometry",[0,0,720,480])
    assert not p.set("float_ticket_geometry",[0,0,10,480])
    assert p.set("order_type","market")
    assert p.set("slippage_bps",25)
    assert p.set("charts",[{"pair":pair,"kind":"candle"},{"pair":pair,"kind":"line"}])
    assert p.set("active_chart",{"pair":pair,"kind":"line"})
    assert p.set("window_size",[1100,680])
    assert p.get("window_size")==[1100,680]
    assert not p.set("quantity","10") and not p.set("limit_price","0.1")
    assert not p.set("secret","should-never-be-written")
    assert not p.set("session_signer",{"authorized":True})
    assert not p.set("order_type","nonsense") and not p.set("slippage_bps",10000)
    assert not p.set("charts",[{"pair":pair,"kind":"line"}])
    assert not p.set("desk_selection",["XLM","TEST:wrong"])
    assert not p.set("research_config",{"initial_cash":"10"})
    other=WorkspacePreferences("testnet",ACCOUNT,settings=settings)
    another=WorkspacePreferences("mainnet",Keypair.random().public_key,settings=settings)
    assert other.get("order_type") is None and another.get("desk_selection") is None
    assert other.get("float_chart_geometry") is None and another.get("desk_panel_order") is None
    assert p.get("order_type")=="market" and p.pair("desk_selection")== (Asset.native(),Asset("TEST",ISSUER))
    assert other.get("window_size")==[1100,680]
    settings.setValue(p.scope+"/slippage_bps",json.dumps(500000))
    assert p.get("slippage_bps",50)==50
    settings.setValue(p.scope+"/charts","{bad")
    assert p.get("charts",[])==[]
    assert p.reset_scope() and p.get("workspace") is None and other.get("window_size")==[1100,680]
    assert "should-never-be-written" not in (tmp_path/"preferences.ini").read_text()


def test_desk_restores_charts_exact_issuer_order_preferences_and_activity(modern,monkeypatch):
    app,window=modern
    view=open_page(app,window,"DexCharting")
    scope=(window.network,window.account_id)
    selected=(Asset.native(),Asset("TEST",B))
    view.open_market(selected)
    view.chart_type_combobox.setCurrentText("line")
    view.add_chart()
    assert view.ticket.pair==selected and view.notebook.currentWidget().kind=="line"
    candle=next(view.notebook.widget(i).chart_widget for i in range(view.notebook.count())
                if view.notebook.widget(i).pair==selected and view.notebook.widget(i).kind=="candle")
    candle.interval.setCurrentIndex(candle.interval.findData(900))
    candle.indicators.setChecked(False)
    candle.volume.setChecked(False)
    view.ticket.order_type.setCurrentIndex(view.ticket.order_type.findData("market"))
    view.ticket.set_side("sell")
    view.ticket.slippage.setCurrentIndex(view.ticket.slippage.findData(25))
    view.ticket.quantity.setText("99")
    view.ticket.price.setText("4.2")
    view.markets.mode.setCurrentIndex(1)
    view.activity.setCurrentIndex(2)
    view._preset("flow")
    view._toggle_panel(view.ticket,view.ticket_toggle,"ticket")
    deck=WorkspacePreferences(*scope).get("charts")
    assert deck and len(deck)>=2
    window.show_frame("Preferences")
    window.show_frame("Home")
    home=window.current_frame
    assert home.tab_widget.tabText(home.tab_widget.currentIndex())=="DexCharting"
    restored=home.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert restored.ticket.pair==selected and restored.notebook.currentWidget().kind=="line"
    assert restored.chart_type_combobox.currentText()=="line"
    assert restored.assets_combobox2.currentData()==selected[1]
    assert restored.ticket.order_type.currentData()=="market"
    assert restored.ticket.side=="sell" and restored.ticket.slippage.currentData()==25
    assert not restored.ticket.quantity.text() and not restored.ticket.price.text()
    assert restored.ticket.order_quote is None
    assert not restored.ticket.review.isEnabled()
    assert restored.markets.mode.currentIndex()==1
    assert restored.activity.tabText(restored.activity.currentIndex())=="My trade history"
    assert restored.ticket.isHidden() and restored.notebook.isHidden()
    candle=next(restored.notebook.widget(i).chart_widget for i in range(restored.notebook.count())
                if restored.notebook.widget(i).pair==selected and restored.notebook.widget(i).kind=="candle")
    assert candle.interval.currentData()==900 and not candle.indicators.isChecked() and not candle.volume.isChecked()
    assert window.signing_session is None


def test_last_network_public_login_and_paper_settings_restore(workspace):
    app,window=workspace
    login=window.current_frame
    login.network.setCurrentText("mainnet")
    login.account_id_entry.setText(ACCOUNT)
    login.remember_me.setChecked(True)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    config=ResearchConfig(initial_cash="225",slippage_bps="35")
    assert window.remember_research_config(config)
    window.logout()
    login=window.current_frame
    assert login.network.currentText()=="mainnet" and login.account_id_entry.text()==ACCOUNT
    assert not login.secret_key_entry.text()
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    assert window.research_config==config
    window.open_account(snapshot(ACCOUNT,"testnet"))
    assert window.research_config==ResearchConfig()
    assert window.signing_session is None


def test_standalone_orderbook_remembers_exact_pair_without_order_terms(modern):
    app,window=modern
    first=open_page(app,window,"OrderBook")
    pair=(Asset.native(),Asset("TEST",B))
    first.pair_selector.addItem("Custom TEST pair",pair)
    index=next(i for i in range(first.pair_selector.count()) if first.pair_selector.itemData(i)==pair)
    first.pair_selector.setCurrentIndex(index)
    window.show_frame("Preferences")
    window.show_frame("Home")
    restored=window.current_frame.tab_widget.currentWidget().layout().itemAt(0).widget()
    assert restored.pair_selector.currentData()==pair
    assert window.signing_session is None
