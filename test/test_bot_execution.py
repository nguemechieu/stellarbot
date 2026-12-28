from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from time import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from stellar_sdk import Keypair,TransactionEnvelope,Network
from stellarbot_app.wallet_operations import WalletOperationError
from stellarbot_app.execution_monitor import ExecutionEvidence
from stellarbot_app.market_watchlist import WatchRow, WatchReport
from src.modules.engine import bot_execution as botx
from src.modules.engine.session_signing import SessionSigner
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from test_original_workspace import workspace


@pytest.fixture
def context(monkeypatch,tmp_path):
    key=Keypair.random()
    issuer=Keypair.random().public_key
    mandate=botx.BotMandate("testnet",key.public_key,"XLM","USD:"+issuer,"1","3",75,2,int(time())+120)
    candle=int(time())//3600*3600-3600
    def context(*args):
        return ({"sequence":"1","subentry_count":1,"num_sponsoring":0,"num_sponsored":0,
          "balances":[{"asset_type":"native","balance":"100","selling_liabilities":"0"},
            {"asset_type":"credit_alphanum4","asset_code":"USD","asset_issuer":issuer,"is_authorized":True,
             "balance":"100","limit":"1000","selling_liabilities":"0","buying_liabilities":"0"}]},Decimal(".5"),100)
    def book(network,pairs,**kwargs):
        now=datetime.now(timezone.utc)
        return WatchReport(network,1,now,(WatchRow(("XLM","USD:"+issuer),"READY",now,
            Decimal("1.999"),Decimal("2.001"),Decimal("2"),Decimal("10")),))
    monkeypatch.setattr(botx,"_context",context)
    monkeypatch.setattr(botx,"scan_watchlist",book)
    journal=PendingOperationJournal(QSettings(str(tmp_path/"bot.ini"),QSettings.IniFormat))
    return key,mandate,candle,journal


@pytest.mark.parametrize("side",["BUY","SELL"])
def test_atomic_direct_conversion_signs_exact_bound_without_resting_offer(context,side):
    key,m,candle,_=context
    intent=botx.build_intent(m,side,candle,"2")
    p=botx.prepare_conversion(intent)
    botx.verify_conversion(p,intent)
    session=SessionSigner(key,m.network,m.account)
    signed=session.sign_bot(p,intent)
    e=TransactionEnvelope.from_xdr(signed,Network.TESTNET_NETWORK_PASSPHRASE)
    assert e.hash_hex()==p.tx_hash and len(e.signatures)==1
    op=e.transaction.operations[0]
    assert op.destination.account_id==m.account and not op.path
    if side=="BUY":
        assert type(op).__name__=="PathPaymentStrictReceive"
        assert Decimal(op.send_max)==Decimal("2.015")
        assert Decimal(op.dest_amount)==1
    else:
        assert type(op).__name__=="PathPaymentStrictSend"
        assert Decimal(op.dest_min)==Decimal("1.985")
        assert Decimal(op.send_amount)==1
    with pytest.raises(WalletOperationError):
        session.sign_bot(p,replace(intent,quote_bound=Decimal("2.1")))
    with pytest.raises(WalletOperationError):
        session.sign_reviewed(p,"buy")
    session.revoke()
    with pytest.raises(WalletOperationError):
        session.sign_bot(p,intent)


def test_bot_mandate_rejects_stale_signal_price_and_missing_mainnet_permission(context,monkeypatch):
    _,m,candle,_=context
    with pytest.raises(WalletOperationError,match="completed"):
        botx.build_intent(m,"BUY",candle-3600,"2")
    with pytest.raises(WalletOperationError,match="quote cap"):
        botx.build_intent(m,"BUY",candle,"30")
    with pytest.raises(WalletOperationError,match="moved"):
        botx.build_intent(m,"BUY",candle,"2.5")
    monkeypatch.setenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS","1")
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_BOT",raising=False)
    with pytest.raises(WalletOperationError,match="disabled"):
        replace(m,network="mainnet").validate()
    monkeypatch.setenv("STELLARBOT_ENABLE_MAINNET_BOT","1")
    replace(m,network="mainnet").validate()


@pytest.mark.parametrize("state",["CONFIRMED","UNCONFIRMED"])
def test_executor_only_submits_once_and_journals_outcome(context,monkeypatch,state):
    key,m,candle,journal=context
    signer=SessionSigner(key,m.network,m.account)
    posts=[]
    monkeypatch.setattr(botx,"verify_local_submission",lambda p:None)
    monkeypatch.setattr(botx,"submit_signed",lambda p,s:posts.append((p,s)))
    def observe(network,account,tx_hash,expiry):
        now=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,tx_hash,expiry,state,now,
            42 if state=="CONFIRMED" else None,now if state=="CONFIRMED" else None,1,100)
    monkeypatch.setattr(botx,"observe_execution",observe)
    executor=botx.BotExecutor(m,signer,lambda:True,journal_factory=lambda:journal)
    if state=="CONFIRMED":
        prepared,result=executor.run("BUY",candle,"2")
        assert result=="CONFIRMED"
        assert (m.network,m.account) not in journal
        # New executor and opposite signal cannot repeat the same market candle.
        second=botx.BotExecutor(m,signer,lambda:True,journal_factory=lambda:journal)
        assert second.run("SELL",candle,"2")[0] is None
    else:
        with pytest.raises(WalletOperationError,match="UNCONFIRMED"):
            executor.run("BUY",candle,"2")
        assert (m.network,m.account) in journal
        with pytest.raises(WalletOperationError,match="Pending"):
            executor.run("BUY",candle,"2")
    assert len(posts)==1


def test_revoked_during_preflight_does_not_sign_or_submit(context,monkeypatch):
    key,m,candle,journal=context
    signer=SessionSigner(key,m.network,m.account)
    monkeypatch.setattr(botx,"verify_local_submission",lambda p:signer.revoke())
    monkeypatch.setattr(botx,"submit_signed",lambda *args:pytest.fail("Unexpected POST"))
    executor=botx.BotExecutor(m,signer,lambda:True,journal_factory=lambda:journal)
    with pytest.raises(WalletOperationError,match="ended"):
        executor.run("BUY",candle,"2")
    assert (m.network,m.account) not in journal

def test_existing_smartbot_executes_once_after_explicit_start(workspace,context,monkeypatch):
    import pandas as pd
    from test_original_workspace import snapshot,pump
    key,m,candle,journal=context
    app,window=workspace
    m=replace(m,max_orders=1)
    signer=SessionSigner(key,m.network,m.account)
    window.open_account(snapshot(m.account,m.network),signing_session=signer)
    window.offline=False
    bot=window.bot
    bars=pd.DataFrame([{"open_time":candle-(47-i)*3600,"close":2.0,
                        "MACD":.2,"Signal":.1,"RSI":20.0} for i in range(48)])
    monkeypatch.setattr(bot,"_fetch_ohlcv",lambda *a:bars)
    monkeypatch.setattr(bot,"_apply_indicators",lambda *a:None)
    monkeypatch.setattr(bot,"refresh_public_records",lambda:None)
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(botx,"verify_local_submission",lambda *a:None)
    posts=[]
    monkeypatch.setattr(botx,"submit_signed",lambda p,s:posts.append((p,s)))
    def observed(network,account,digest,expires):
        now=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,digest,expires,"CONFIRMED",now,42,now,1,100)
    monkeypatch.setattr(botx,"observe_execution",observed)
    try:
        window.start_automated_bot(m)
        pump(app,lambda:bot.thread is not None and not bot.thread.is_alive())
        assert len(posts)==1 and len(bot.trade_history)==1
        assert bot.trade_history.iloc[0]["result"]=="CONFIRMED"
        assert not bot.running and bot.test_mode and bot.automation is None
        assert window.server_msg["status"]=="STOPPED"
        assert not bot.keypair.can_sign()
    finally:
        window.offline=True
        window.stop_bot()


def test_mandate_dialog_does_not_start_without_user_action(workspace,monkeypatch):
    from test_original_workspace import snapshot
    from src.modules.frames.bot_mandate_dialog import BotMandateDialog
    key=Keypair.random()
    app,window=workspace
    window.open_account(snapshot(key.public_key,"testnet"),
                        signing_session=SessionSigner(key,"testnet",key.public_key))
    window.offline=False
    calls=[]
    monkeypatch.setattr(window,"start_automated_bot",lambda mandate:calls.append(mandate))
    dialog=BotMandateDialog(window)
    assert not calls
    dialog.start()
    assert len(calls)==1 and calls[0].max_orders==1 and calls[0].quantity=="1"
    window.offline=True

def test_reject_external_destination_even_with_valid_recomputed_hash(context):
    from stellar_sdk import Account,Asset,TransactionBuilder
    from stellarbot_app.wallet_operations import PreparedOperation
    key,m,candle,_=context
    intent=botx.build_intent(m,"BUY",candle,"2")
    expires=int(time())+20
    base,quote=botx._pair(m.account,m.base,m.quote)
    envelope=TransactionBuilder(Account(m.account,1),Network.TESTNET_NETWORK_PASSPHRASE,100).add_time_bounds(0,expires).append_path_payment_strict_receive_op(
        Keypair.random().public_key,quote,str(intent.quote_bound),base,"1",[]).build()
    tampered=PreparedOperation(m.network,m.account,envelope.to_xdr(),envelope.hash_hex(),expires,"Changed destination")
    with pytest.raises(WalletOperationError,match="differs"):
        SessionSigner(key,m.network,m.account).sign_bot(tampered,intent)


def test_stop_after_journal_reservation_prevents_post(context,monkeypatch):
    key,m,candle,journal=context
    signer=SessionSigner(key,m.network,m.account)
    running=[True]
    orig=journal.reserve_bot
    def reserve(*args):
        orig(*args)
        running[0]=False
    monkeypatch.setattr(journal,"reserve_bot",reserve)
    monkeypatch.setattr(botx,"verify_local_submission",lambda *a:None)
    monkeypatch.setattr(botx,"submit_signed",lambda *args:pytest.fail("POST after stop"))
    executor=botx.BotExecutor(m,signer,lambda:running[0],journal_factory=lambda:journal)
    with pytest.raises(WalletOperationError,match="revoked"):
        executor.run("BUY",candle,"2")
    assert (m.network,m.account) in journal
