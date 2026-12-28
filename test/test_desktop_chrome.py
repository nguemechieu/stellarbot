from PySide6.QtCore import QRect
from PySide6.QtGui import QAction
from stellarbot_app.workspace_preferences import WorkspacePreferences
from src.modules.frames.desktop_chrome import desktop_style, recover_geometry
from test_original_workspace import workspace, snapshot


def test_geometry_recovers_removed_display_and_keeps_negative_origin():
    primary=QRect(0,0,1920,1080)
    secondary=QRect(-1600,0,1600,900)
    assert recover_geometry([-1500,30],[1000,600],[primary,secondary])==QRect(-1500,30,1000,600)
    restored=recover_geometry([-1500,30],[1500,820],[primary])
    assert primary.contains(restored)
    assert recover_geometry([1800,1000],[1100,650],[primary])==QRect(820,430,1100,650)
    assert recover_geometry(None,None,[])==QRect(100,100,1550,850)


def test_appearance_uses_validated_global_preference(workspace):
    app,window=workspace
    window.open_account(snapshot())
    window.show_frame("Preferences")
    prefs=window.current_frame
    prefs.appearance.setCurrentIndex(prefs.appearance.findData("light"))
    assert WorkspacePreferences().get("appearance")=="light"
    assert "#F1F5F9" in window.styleSheet()
    assert not WorkspacePreferences().set("appearance","arbitrary")
    assert not WorkspacePreferences().set("window_position",[9999999,0])
    assert window.apply_appearance("dark")
    assert "#0D1725" in window.styleSheet()
    assert desktop_style("light") != desktop_style("dark")
    assert window.signing_session is None


def test_shell_observation_navigation_and_stop(workspace,monkeypatch):
    app,window=workspace
    window.open_account(snapshot())
    home=window.current_frame
    assert "Offline" in home.connection_state.text()
    assert "5" in home.portfolio_state.text()
    assert not home.stop_button.isEnabled()
    actions={a.text():a for a in home.findChildren(QAction)}
    assert actions["Trading terminal"].shortcut().toString()=="Ctrl+1"
    actions["Trading terminal"].trigger()
    assert home.tab_widget.tabText(home.tab_widget.currentIndex())=="DexCharting"
    calls=[]
    monkeypatch.setattr(window,"stop_bot",lambda: calls.append("stop"))
    window.bot.running=True
    home._update_observation()
    assert home.stop_button.isEnabled()
    home.stop_button.click()
    assert calls==["stop"]
    window.bot.running=False
    window.bot.records.unavailable("balances")
    home._update_observation()
    assert "unavailable" in home.portfolio_state.text()
    assert window.signing_session is None


def test_terminal_sidebar_can_be_hidden_and_restored(workspace):
    app,window=workspace
    window.open_account(snapshot())
    home=window.current_frame
    assert not home.nav_frame.isHidden() and home.nav_toggle.isHidden()
    home._open_page("DexCharting")
    assert not home.nav_toggle.isHidden()
    home.nav_toggle.click()
    assert home.nav_frame.isHidden()
    assert home.nav_toggle.text()=="Show navigation"
    assert WorkspacePreferences.from_controller(window).get("terminal_nav_collapsed")
    home._open_page("Dashboard")
    assert not home.nav_frame.isHidden() and home.nav_toggle.isHidden()
    home._open_page("DexCharting")
    assert home.nav_frame.isHidden()
    home._focus_navigation()
    assert not home.nav_frame.isHidden()
    assert not WorkspacePreferences.from_controller(window).get("terminal_nav_collapsed")
