"""Regression tests for the real GUI, local signing gate and one-shot dispatch."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from stellar_sdk import Asset, Keypair, TransactionEnvelope

from stellarbot_app.dex_orders import prepare_limit
from stellarbot_app.dex_market import market_intent, prepare_market
from stellarbot_app.wallet_operations import PASSPHRASES, HORIZON, WalletOperationError, submit_signed
from stellarbot_app.execution_monitor import ExecutionEvidence
from src.modules.engine.session_signing import SessionSigner
from src.modules.engine import session_signing as signing
from src.modules.engine.bot_execution import network_allowed
from src.modules.frames import wallet_operation_dialog as operations
from src.modules.frames import dex_terminal_panels as panels
from src.modules.frames.home import Home
from stellarbot_app.settings_manager import SettingsManager
from test_dex_orders import KEY, ACCOUNT, TOKEN, ISSUER, provider, Response
from test_dex_market import quote
from test_original_workspace import pump, workspace


def mainnet_provider(*,after=None, sequence="10"):
    fallback=provider()
    def get(url,**kw):
        assert url.startswith(HORIZON["mainnet"])
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["mainnet"]})
        if url.endswith("/"+ACCOUNT):
            row=fallback(url,**kw).payload
            row.update(sequence=sequence,thresholds={"med_threshold":1},
                       signers=[{"key":ACCOUNT,"type":"ed25519_public_key","weight":1}])
            return Response(row)
        if "/transactions/" in url:
            return Response({"hash":url.rsplit("/",1)[-1],"successful":True,"ledger":100})
        if after:
            after()
        return fallback(url,**kw)
    return get


@pytest.mark.parametrize("kind",["limit","market"])
@pytest.mark.parametrize("side",["buy","sell"])
def test_mainnet_manual_session_submits_exact_order_once_without_env(monkeypatch,kind,side):
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_BOT",raising=False)
    get=mainnet_provider()
    permitted=SessionSigner(KEY,"mainnet",ACCOUNT,mainnet_manual=True)
    blocked=SessionSigner(KEY,"mainnet",ACCOUNT)
    terms=(side,"XLM",TOKEN,"10","0.2") if kind=="limit" else None
    intent=market_intent(quote(side,(1,5),"mainnet"),"10") if kind=="market" else None
    prepared=(prepare_limit("mainnet",ACCOUNT,*terms,getter=get) if terms
              else prepare_market(intent,getter=get))
    def sign(signer):
        return signer.sign_limit(prepared,terms) if terms else signer.sign_market(prepared,intent)
    with pytest.raises(WalletOperationError,match="opt-in"):
        sign(blocked)
    signed=sign(permitted)
    assert permitted.permits_manual_order("mainnet",ACCOUNT)
    assert not blocked.permits_manual_order("mainnet",ACCOUNT)
    assert not network_allowed("mainnet")
    posts=[]
    def post(url,**kw):
        assert url==HORIZON["mainnet"]+"/transactions"
        xdr=TransactionEnvelope.from_xdr(kw["data"]["tx"],PASSPHRASES["mainnet"])
        assert xdr.hash_hex()==prepared.tx_hash
        KEY.verify(xdr.hash(),xdr.signatures[0].signature)
        posts.append(xdr.hash_hex())
        return Response({"hash":prepared.tx_hash})
    # Generic wallet and bot submission do not inherit the new manual consent.
    with pytest.raises(WalletOperationError,match="opt-in"):
        submit_signed(prepared,signed,getter=get,poster=post)
    with pytest.raises(WalletOperationError,match="opt-in"):
        permitted.sign_reviewed(prepared,side)
    wrong=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES["mainnet"])
    wrong.sign(Keypair.random())
    with pytest.raises(WalletOperationError,match="signed order"):
        permitted.submit_manual_order(prepared,wrong.to_xdr(),terms=terms,intent=intent,
                                      current=lambda:True,getter=get,poster=post)
    with pytest.raises(WalletOperationError):
        permitted.submit_manual_order(prepared,signed,terms=terms,intent=intent,
                                      current=lambda:False,getter=get,poster=post)
    assert not posts
    assert permitted.submit_manual_order(prepared,signed,terms=terms,intent=intent,
                                         current=lambda:True,getter=get,poster=post)=="CONFIRMED"
    assert posts==[prepared.tx_hash]


@pytest.mark.parametrize("cause",["sequence","revoke","expired","wrong_terms"])
def test_preflight_blocks_mainnet_dispatch(monkeypatch,cause):
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    clock=[10.0]
    session=SessionSigner(KEY,"mainnet",ACCOUNT,clock=lambda:clock[0],mainnet_manual=True)
    terms=("buy","XLM",TOKEN,"10","0.2")
    prepared=prepare_limit("mainnet",ACCOUNT,*terms,getter=mainnet_provider())
    signed=session.sign_limit(prepared,terms)
    if cause=="wrong_terms":
        terms=(*terms[:-2],"11",terms[-1])
    if cause=="expired":
        clock[0]+=901
    get=mainnet_provider(sequence="11" if cause=="sequence" else "10",
                         after=session.revoke if cause=="revoke" else None)
    with pytest.raises(WalletOperationError):
        session.submit_manual_order(prepared,signed,terms=terms,current=lambda:True,getter=get,
                                    poster=lambda *a,**k:pytest.fail("Forbidden financial POST"))


def test_mainnet_login_opt_in_and_real_ticket_submit(monkeypatch,tmp_path,workspace):
    app,window=workspace
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    login=window.current_frame
    login.network.setCurrentText("mainnet")
    assert not login.mainnet_order_opt_in.isChecked()
    assert not login.mainnet_order_opt_in.isEnabled()
    login.account_id_entry.setText(ACCOUNT)
    login.secret_key_entry.setText(KEY.secret)
    login.signing_opt_in.setChecked(True)
    assert login.mainnet_order_opt_in.isEnabled()
    login.mainnet_order_opt_in.setChecked(True)
    # Changing scope revokes the toggle; grant again explicitly.
    login.network.setCurrentText("testnet")
    assert not login.mainnet_order_opt_in.isChecked()
    login.network.setCurrentText("mainnet")
    login.mainnet_order_opt_in.setChecked(True)
    login.remember_me.setChecked(True)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    session=window.signing_session
    assert session.permits_manual_order("mainnet",ACCOUNT)
    assert KEY.secret not in SettingsManager.SETTINGS_FILE.read_text()
    assert "mainnet_manual" not in SettingsManager.SETTINGS_FILE.read_text()
    window.offline=False
    journal=operations.PendingOperationJournal(QSettings(str(tmp_path/"ticket.ini"),QSettings.IniFormat))
    monkeypatch.setattr(operations,"PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(operations,"prepare_limit",lambda *a:prepare_limit(*a,getter=mainnet_provider()))
    monkeypatch.setattr(signing,"verify_local_submission",lambda p,**kw:None)
    posts=[]
    def transport(p,signed,*,before_post,**kw):
        before_post()
        assert journal[(p.network,p.account)]==(p.tx_hash,p.expires)
        posts.append(p.tx_hash)
    monkeypatch.setattr(signing,"_submit_verified_signed",transport)
    def observe(network,account,digest,expires):
        now=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,digest,expires,"CONFIRMED",now,100,now,1,100)
    monkeypatch.setattr(operations,"observe_execution",observe)
    monkeypatch.setattr(window.bot,"refresh_public_records",lambda:None)
    monkeypatch.setattr(QMessageBox,"question",lambda *a:pytest.fail("Unexpected second confirmation"))
    ticket=panels.OrderTicket(None,window,window.bot)
    ticket.set_market((Asset.native(),Asset("USDC",ISSUER)))
    assert "quantity" in ticket.blocker.text()
    ticket.quantity.setText("10")
    assert "limit price" in ticket.blocker.text()
    ticket.price.setText("0.2")
    assert ticket.review.isEnabled()
    def exec_dialog(self):
        assert self.prepare.isHidden() and self.signed.isHidden()
        self.show()
        pump(app,lambda:not self.busy and self.attempted)
        assert "CONFIRMED ON LEDGER" in self.status.text()
        return QDialog.Rejected
    monkeypatch.setattr(operations.WalletOperationDialog,"exec",exec_dialog)
    ticket.review.click()
    assert len(posts)==1 and ("mainnet",ACCOUNT) not in journal
    assert "CONFIRMED ON LEDGER" in ticket.status.text()
    assert not ticket.quantity.text()
    window.revoke_signing()
    ticket.refresh_ticket()
    assert not ticket.review.isEnabled() and not ticket.enable_trading.isHidden()
    ticket.close()
    window.offline=True


def test_pending_recovery_is_read_only_and_available_without_key(monkeypatch,tmp_path):
    app=QApplication.instance() or QApplication([])
    ctl=SimpleNamespace(network="mainnet",account_id=ACCOUNT,signing_session=None,bot=object(),offline=False)
    journal=operations.PendingOperationJournal(QSettings(str(tmp_path/"pending.ini"),QSettings.IniFormat))
    p=prepare_limit("mainnet",ACCOUNT,"buy","XLM",TOKEN,"10","0.2",getter=mainnet_provider())
    journal.reserve_direct_order(("mainnet",ACCOUNT),p,"buy")
    monkeypatch.setattr(operations,"PendingOperationJournal",lambda:journal)
    ticket=panels.OrderTicket(None,ctl,ctl.bot)
    ticket.set_market((Asset.native(),Asset("USDC",ISSUER)))
    assert not ticket.review.isEnabled() and not ticket.pending_check.isHidden()
    assert "outstanding" in ticket.blocker.text()
    monkeypatch.setattr(operations,"prepare_limit",lambda *a:pytest.fail("Reconciliation prepared a new order"))
    monkeypatch.setattr(operations,"submit_signed",lambda *a:pytest.fail("Reconciliation dispatched a new order"))
    def observe(network,account,digest,expires):
        now=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,digest,expires,"FAILED_ON_LEDGER",now,100,now,1,100)
    monkeypatch.setattr(operations,"observe_execution",observe)
    def exec_dialog(self):
        assert self.reconcile_only and self.prepare.isHidden()
        self._prepare()
        self.check.click()
        pump(app,lambda:not self.busy and self.attempted)
        return QDialog.Rejected
    monkeypatch.setattr(operations.WalletOperationDialog,"exec",exec_dialog)
    ticket.pending_check.click()
    assert ("mainnet",ACCOUNT) not in journal
    assert "FAILED ON LEDGER" in ticket.status.text()
    assert not ticket.review.isEnabled()
    ticket.close()


def test_insufficient_xlm_preflight_explains_spendable_amount_and_reserve():
    with pytest.raises(WalletOperationError,match="spendable after fees and reserves"):
        prepare_limit("testnet",ACCOUNT,"sell","XLM",TOKEN,"1","0.2",getter=provider(xlm="2.1"))


def test_standalone_ticket_uses_shared_style_and_preserves_modal_on_enable(monkeypatch):
    app=QApplication.instance() or QApplication([])
    events=[]
    ctl=SimpleNamespace(network="mainnet",account_id=ACCOUNT,signing_session=None,bot=object(),offline=False)
    def authorize():
        events.append("authorized")
        ctl.signing_session=SessionSigner(KEY,"mainnet",ACCOUNT,mainnet_manual=True)
        return True
    ctl.authorize_manual_trading=authorize
    ctl.logout=lambda:pytest.fail("Trading authorization must not log out")
    outer=QDialog()
    outer.finished.connect(lambda *_:events.append("closed"))
    ticket=panels.OrderTicket(outer,ctl,ctl.bot)
    ticket.set_market((Asset.native(),Asset("USDC",ISSUER)))
    ticket.quantity.setText("10")
    ticket.price.setText("0.2")
    assert "#dexBuySide:checked" in ticket.styleSheet()
    assert "#dexSellSide:checked" in ticket.styleSheet()
    assert 'background:#111820' in ticket.styleSheet()
    outer.show()
    ticket.enable_trading.click()
    assert events==["authorized"]
    assert outer.isVisible() and ticket.review.isEnabled()
    assert ticket.quantity.text()=="10" and ticket.price.text()=="0.2"
    outer.close()
