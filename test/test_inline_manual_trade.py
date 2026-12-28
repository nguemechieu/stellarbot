"""One-click manual order execution and offer management; all provider posts are fixtures."""
from datetime import datetime, timezone
from dataclasses import replace
from decimal import Decimal

import pytest
from PySide6.QtCore import QSettings
from stellar_sdk import ManageBuyOffer, ManageSellOffer, TransactionEnvelope

from src.modules.frames import manual_trade_runner as runner
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from src.modules.engine import session_signing as signing
from src.modules.engine.session_signing import SessionSigner
from stellarbot_app.dex_orders import parse_offer, prepare_limit, prepare_amend, prepare_cancel, verify_offer_change_intent
from stellarbot_app.dex_market import market_intent, prepare_market
from stellarbot_app.execution_monitor import ExecutionEvidence
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError
from test_dex_orders import ACCOUNT, KEY, TOKEN, offer
from test_dex_market import quote
from test_manual_order_ticket import mainnet_provider
from test_original_workspace import workspace


def obs(network,account,digest,expires,state="CONFIRMED"):
    now=datetime.now(timezone.utc).isoformat()
    fields=(100,now,1,100) if state in ("CONFIRMED","FAILED_ON_LEDGER") else (None,None,None,None)
    return ExecutionEvidence(network,account,digest,expires,state,now,*fields)


@pytest.fixture
def dispatch(monkeypatch,tmp_path):
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    path=str(tmp_path/"inline.ini")
    def journal():
        return PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    monkeypatch.setattr(runner,"PendingOperationJournal",journal)
    getter=mainnet_provider()
    monkeypatch.setattr(runner,"prepare_limit",lambda *a:prepare_limit(*a,getter=getter))
    monkeypatch.setattr(runner,"prepare_market",lambda *a:prepare_market(*a,getter=getter))
    monkeypatch.setattr(runner,"prepare_cancel",lambda *a:prepare_cancel(*a,getter=getter))
    monkeypatch.setattr(runner,"prepare_amend",lambda *a:prepare_amend(*a,getter=getter))
    monkeypatch.setattr(signing,"verify_local_submission",lambda p,**kw:None)
    posts=[]
    def post(p,signed,*,before_post,**kw):
        before_post()
        assert journal()[(p.network,p.account)]==(p.tx_hash,p.expires)
        env=TransactionEnvelope.from_xdr(signed,PASSPHRASES[p.network])
        assert env.hash_hex()==p.tx_hash
        KEY.verify(env.hash(),env.signatures[0].signature)
        posts.append((p,env.transaction.operations[0]))
    monkeypatch.setattr(signing,"_submit_verified_signed",post)
    monkeypatch.setattr(runner,"observe_execution",obs)
    return journal,posts


@pytest.mark.parametrize("kind",["limit_buy","limit_sell","market_buy","market_sell","amend","cancel"])
def test_manual_trading_session_authorizes_all_exact_manual_operations(dispatch,kind):
    journal,posts=dispatch
    scope=("mainnet",ACCOUNT)
    session=SessionSigner(KEY,*scope,mainnet_manual=True)
    if kind.startswith("limit"):
        side=kind.split("_")[1]
        args={"terms":(side,"XLM",TOKEN,"10","0.2")}
    elif kind.startswith("market"):
        side=kind.split("_")[1]
        args={"intent":market_intent(quote(side,(1,5),"mainnet"),"10")}
    else:
        selected=parse_offer(offer(),ACCOUNT)
        args={"offer_change":(kind,selected,"3","1/4") if kind=="amend" else (kind,selected)}
    result=runner.execute_order(scope,session,lambda:True,**args)
    assert result.state=="CONFIRMED" and result.attempted and not result.error
    assert len(posts)==1 and scope not in journal()
    p,op=posts[0]
    if kind=="limit_buy":
        assert type(op) is ManageBuyOffer and Decimal(op.amount)==10
    elif kind=="limit_sell":
        assert type(op) is ManageSellOffer and Decimal(op.amount)==10
    elif kind=="market_buy":
        assert type(op).__name__=="PathPaymentStrictReceive"
    elif kind=="market_sell":
        assert type(op).__name__=="PathPaymentStrictSend"
    else:
        assert type(op) is ManageSellOffer and op.offer_id==42
        assert Decimal(op.amount)==(3 if kind=="amend" else 0)
    assert journal().evidence(scope,p.tx_hash).state=="CONFIRMED"


def test_failed_or_uncertain_inline_orders_do_not_replay(dispatch,monkeypatch):
    journal,posts=dispatch
    scope=("mainnet",ACCOUNT)
    session=SessionSigner(KEY,*scope,mainnet_manual=True)
    args={"terms":("buy","XLM",TOKEN,"10","0.2")}
    monkeypatch.setattr(runner,"observe_execution",lambda *a:obs(*a,state="AWAITING_LEDGER"))
    result=runner.execute_order(scope,session,lambda:True,**args)
    assert result.error and result.attempted and scope in journal()
    assert runner.execute_order(scope,session,lambda:True,**args).state=="BLOCKED"
    assert len(posts)==1
    monkeypatch.setattr(runner,"observe_execution",lambda *a:obs(*a,state="FAILED_ON_LEDGER"))
    result=runner.reconcile_order(scope)
    assert result.state=="FAILED_ON_LEDGER" and result.error and scope not in journal()
    assert len(posts)==1


def test_preflight_failure_and_revocation_before_post(dispatch,monkeypatch):
    journal,posts=dispatch
    scope=("mainnet",ACCOUNT)
    session=SessionSigner(KEY,*scope,mainnet_manual=True)
    args={"terms":("buy","XLM",TOKEN,"10","0.2")}
    original=runner.prepare_limit
    def bad(*args):
        raise WalletOperationError("Insufficient available XLM after fees and reserves.")
    monkeypatch.setattr(runner,"prepare_limit",bad)
    result=runner.execute_order(scope,session,lambda:True,**args)
    assert result.state=="BLOCKED" and "Insufficient" in result.error and not result.attempted
    assert scope not in journal() and not posts
    monkeypatch.setattr(runner,"prepare_limit",original)
    monkeypatch.setattr(signing,"verify_local_submission",lambda *a,**kw:session.revoke())
    result=runner.execute_order(scope,session,lambda:True,**args)
    assert result.state=="UNCONFIRMED" and result.error and scope in journal() and not posts


def test_offer_change_cannot_change_offer_id_owner_or_terms():
    selected=parse_offer(offer(),ACCOUNT)
    prepared=prepare_amend("mainnet",ACCOUNT,selected,"3","1/4",getter=mainnet_provider())
    s=SessionSigner(KEY,"mainnet",ACCOUNT,mainnet_manual=True)
    assert s.sign_offer_change(prepared,("amend",selected,"3","1/4"))
    for terms in (("amend",replace(selected,offer_id=43),"3","1/4"),
                  ("amend",replace(selected,seller=TOKEN.split(":")[1]),"3","1/4"),
                  ("amend",selected,"4","1/4"),("amend",selected,"3","1/5"),("cancel",selected)):
        with pytest.raises(WalletOperationError):
            s.sign_offer_change(prepared,terms)


def test_offer_buttons_dispatch_without_receipt_or_cancel_confirmation(monkeypatch,workspace):
    from PySide6.QtWidgets import QDialog
    from src.modules.frames.offers import Offers, OfferAmendDialog
    from test_original_workspace import snapshot
    app,window=workspace
    window.open_account(snapshot(ACCOUNT,"mainnet"),signing_session=SessionSigner(KEY,"mainnet",ACCOUNT,mainnet_manual=True))
    window.offline=False
    view=Offers(None,window)
    selected=parse_offer(offer(),ACCOUNT)
    monkeypatch.setattr(view,"selected_record",lambda:offer())
    calls=[]
    monkeypatch.setattr(view.runner,"start",lambda **kw:(calls.append(kw),True)[1])
    monkeypatch.setattr(QDialog,"exec",lambda *_:pytest.fail("Unnecessary cancel/receipt dialog"))
    view.cancel_button.click()
    assert calls==[{"offer_change":("cancel",selected)}]
    # Amendment asks only for editable order terms, not a second authorization or receipt.
    def edit(self):
        self.quantity.setText("3")
        self.price.setText("1/4")
        self._apply()
        return self.result()
    monkeypatch.setattr(OfferAmendDialog,"exec",edit)
    view.amend_button.click()
    assert calls[-1]=={"offer_change":("amend",selected,"3","1/4")}
    view.close()
    window.offline=True
