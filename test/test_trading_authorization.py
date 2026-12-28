"""In-place desktop authorization: no logout, credential persistence or order replay."""
import pytest
from PySide6.QtWidgets import QDialog, QLineEdit
from stellar_sdk import Asset, Keypair

from src.modules.engine.session_signing import SessionSigner, SESSION_SECONDS
from src.modules.frames.dex_terminal_panels import OrderTicket
from src.modules.frames.home import Home
from src.modules.frames.trading_authorization import TradingAuthorizationDialog
from stellarbot_app.settings_manager import SettingsManager
from stellarbot_app.wallet_operations import WalletOperationError
from test_dex_orders import KEY, ACCOUNT, ISSUER
from test_original_workspace import pump, workspace, snapshot


def public_login(app,window,network="mainnet"):
    login=window.current_frame
    login.network.setCurrentText(network)
    login.account_id_entry.setText(ACCOUNT)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    window.offline=False
    return window.current_frame


@pytest.mark.parametrize("network",["mainnet","testnet"])
def test_watch_only_ticket_enables_trading_in_place_without_reconnect(monkeypatch,workspace,network):
    app,window=workspace
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    home=public_login(app,window,network)
    bot=window.bot
    # Keep the connected account, active workspace and entered order ticket.
    home.tab_widget.setCurrentIndex(1)
    active=home.tab_widget.currentWidget()
    ticket=OrderTicket(None,window,bot)
    ticket.set_market((Asset.native(),Asset("USDC",ISSUER)))
    ticket.quantity.setText("10")
    ticket.price.setText("0.2")
    assert not ticket.review.isEnabled() and not ticket.enable_trading.isHidden()
    assert not window.manual_trading_ready()
    calls=[]
    def exec_dialog(self):
        calls.append((self.network,self.account,self.existing))
        assert self.secret.echoMode()==QLineEdit.Password
        assert not self.enable.isEnabled()
        self.secret.setText(Keypair.random().secret)
        self.consent.setChecked(True)
        self.enable.click()
        assert self.status.isHidden() is False
        assert not self.secret.text() and not self.enable.isEnabled()
        self.secret.setText(KEY.secret)
        self.enable.click()
        assert not self.secret.text()
        return self.result()
    monkeypatch.setattr(TradingAuthorizationDialog,"exec",exec_dialog)
    original_logout=window.logout
    monkeypatch.setattr(window,"logout",lambda *a,**kw:pytest.fail("Logout during authorization"))
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",
                        lambda *a,**kw:pytest.fail("Authorization sent a transaction"))
    ticket.enable_trading.click()
    assert calls==[(network,ACCOUNT,False)]
    assert window.current_frame is home and window.bot is bot and home.tab_widget.currentWidget() is active
    assert window.account_id==ACCOUNT and window.network==network
    assert window.manual_trading_ready() and ticket.review.isEnabled()
    assert ticket.quantity.text()=="10" and ticket.price.text()=="0.2"
    assert "Trading enabled" in ticket.status.text()
    assert window.signing_session.remaining()<=SESSION_SECONDS
    home._update_signing_state()
    assert "TRADING" in home.signing_state.text() and home.enable_trading.isHidden()
    assert KEY.secret not in SettingsManager.SETTINGS_FILE.read_text() if SettingsManager.SETTINGS_FILE.exists() else True
    assert not window.bot.keypair.can_sign()
    ticket.close()
    window.offline=True
    monkeypatch.setattr(window,"logout",original_logout)


def test_active_mainnet_signer_can_grant_manual_permission_without_key_or_extension(monkeypatch,workspace):
    app,window=workspace
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    clock=[10.0]
    session=SessionSigner(KEY,"mainnet",ACCOUNT,clock=lambda:clock[0])
    window.open_account(snapshot(ACCOUNT,"mainnet"),signing_session=session)
    window.offline=False
    home=window.current_frame
    clock[0]+=120
    remaining=session.remaining()
    assert not window.manual_trading_ready()
    def exec_dialog(self):
        assert self.existing and self.secret.isHidden() and not self.secret.isEnabled()
        assert self.scope_label.toolTip()==ACCOUNT
        assert ACCOUNT==self.scope_label.text().split(" · ",1)[1].replace("\n","")
        assert "#0D1725" in self.styleSheet()
        assert not self.enable.isEnabled()
        self.consent.setChecked(True)
        self.enable.click()
        assert self._candidate is None
        return self.result()
    monkeypatch.setattr(TradingAuthorizationDialog,"exec",exec_dialog)
    home._update_signing_state()
    assert not home.enable_trading.isHidden()
    home.enable_trading.click()
    assert window.current_frame is home and window.signing_session is session
    assert window.manual_trading_ready()
    assert session.remaining()==remaining
    assert home.enable_trading.isHidden()
    # A currently authorized signer is reused without opening a dialog.
    monkeypatch.setattr(TradingAuthorizationDialog,"exec",lambda *_:pytest.fail("Unnecessary key dialog"))
    assert window.authorize_manual_trading()
    clock[0]+=SESSION_SECONDS
    assert not window.manual_trading_ready()
    assert not window.signing_remaining()
    window.offline=True


@pytest.mark.parametrize("action",["cancel","lock","logout","account_change"])
def test_pending_authorization_does_not_survive_cancel_lock_or_scope_change(monkeypatch,workspace,action):
    app,window=workspace
    home=public_login(app,window)
    candidates=[]
    def exec_dialog(self):
        self.secret.setText(KEY.secret)
        if action=="cancel":
            self.reject()
            assert not self.secret.text()
            return self.result()
        self.consent.setChecked(True)
        self.enable.click()
        assert self._candidate is not None
        candidates.append(self._candidate)
        if action=="lock":
            window.revoke_signing()
        elif action=="logout":
            window.logout()
        else:
            window.offline=True
            window.open_account(snapshot(Keypair.random().public_key,"testnet"))
            window.offline=False
        return self.result()
    monkeypatch.setattr(TradingAuthorizationDialog,"exec",exec_dialog)
    assert not window.authorize_manual_trading()
    assert window.signing_session is None
    assert all(not candidate.remaining() for candidate in candidates)
    window.offline=True


def test_stale_or_foreign_signer_cannot_gain_consent():
    clock=[10.]
    s=SessionSigner(KEY,"mainnet",ACCOUNT,clock=lambda:clock[0])
    with pytest.raises(WalletOperationError):
        s.authorize_manual_orders("testnet",ACCOUNT)
    with pytest.raises(WalletOperationError):
        s.authorize_manual_orders("mainnet",Keypair.random().public_key)
    clock[0]+=SESSION_SECONDS
    with pytest.raises(WalletOperationError):
        s.authorize_manual_orders("mainnet",ACCOUNT)


@pytest.mark.parametrize("case",["expiry","bare_accept"])
def test_existing_signer_cannot_receive_grant_after_expiry_or_without_consent(monkeypatch,workspace,case):
    app,window=workspace
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    clock=[10.0]
    signer=SessionSigner(KEY,"mainnet",ACCOUNT,clock=lambda:clock[0])
    window.open_account(snapshot(ACCOUNT,"mainnet"),signing_session=signer)
    window.offline=False
    home=window.current_frame
    def exec_dialog(self):
        assert self.existing
        if case=="expiry":
            self.consent.setChecked(True)
            self.enable.click()
            clock[0]+=SESSION_SECONDS
        else:
            self.accept()  # accepting without the actual checked consent is insufficient
        return self.result()
    monkeypatch.setattr(TradingAuthorizationDialog,"exec",exec_dialog)
    assert not window.authorize_manual_trading()
    assert window.current_frame is home
    assert not window.manual_trading_ready()
    window.offline=True
