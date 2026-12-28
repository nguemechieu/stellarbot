from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from stellar_sdk import Asset, Keypair, TransactionEnvelope, Network

from stellarbot_app.dex_market import OrderQuote, market_intent, prepare_market, verify_market_intent, read_order_quote
from stellarbot_app.dex_orders import prepare_limit, order_price, verify_limit_intent
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError
from stellarbot_app.market_watchlist import read_depth_with_fallback, read_verified_depth
from src.modules.engine.session_signing import SessionSigner
from src.modules.frames import wallet_operation_dialog as module
from test_dex_orders import KEY, ACCOUNT, TOKEN, ISSUER, provider, Response, native, issued
from test_original_workspace import pump, snapshot, workspace


def quote(side="buy",ratio=(2,1),network="testnet"):
    now=datetime.now(timezone.utc)
    return OrderQuote(network,ACCOUNT,"XLM",TOKEN,side,ratio,now,now)


def book_payload(*,bids=True,asks=True):
    return {"base":native(),"counter":issued(),
            "bids":[{"price_r":{"n":1,"d":3},"price":"0.3333333","amount":"10"}] if bids else [],
            "asks":[{"price_r":{"n":2,"d":3},"price":"0.6666667","amount":"10"}] if asks else []}


def reader(*,bids=True,asks=True,stale=False,bad_pair=False,fail=False,missing_ratio=False):
    def get(url,**kwargs):
        if fail:
            raise WalletOperationError("Provider unavailable.")
        assert kwargs["headers"]["Cache-Control"]=="no-cache"
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["testnet"]})
        if url.endswith("/ledgers"):
            closed=datetime.now(timezone.utc)-timedelta(seconds=40 if stale else 1)
            return Response({"_embedded":{"records":[{"sequence":100,"closed_at":closed.isoformat()}]}})
        if url.endswith("/order_book"):
            assert kwargs["params"]["limit"]==20 and kwargs["params"]["buying_asset_issuer"]==ISSUER
            data=book_payload(bids=bids,asks=asks)
            if bad_pair:
                data["counter"]["asset_issuer"]=Keypair.random().public_key
            if missing_ratio and data["asks"]:
                del data["asks"][0]["price_r"]
            return Response(data)
        raise AssertionError(url)
    return get


@pytest.mark.parametrize("side,ratio",[("buy",(2,3)),("sell",(1,3))])
def test_exact_book_current_price_and_fraction_limit(side,ratio):
    q=read_order_quote("testnet",ACCOUNT,side,"XLM",TOKEN,getter=reader())
    assert q.ratio==ratio and q.exact_limit()==f"{ratio[0]}/{ratio[1]}"
    p=prepare_limit("testnet",ACCOUNT,side,"XLM",TOKEN,"10",q.exact_limit(),getter=provider())
    verify_limit_intent(p,side,"XLM",TOKEN,"10",q.exact_limit())
    op=TransactionEnvelope.from_xdr(p.xdr,Network.TESTNET_NETWORK_PASSPHRASE).transaction.operations[0]
    assert (op.price.n,op.price.d)==ratio and op.offer_id==0
    assert order_price("2/6").n==1 and order_price("2/6").d==3


@pytest.mark.parametrize("kwargs",[{"asks":False},{"bad_pair":True},{"stale":True},{"fail":True},{"missing_ratio":True}])
def test_quote_unavailable_when_side_missing_invalid_or_stale(kwargs):
    with pytest.raises(WalletOperationError):
        read_order_quote("testnet",ACCOUNT,"buy","XLM",TOKEN,getter=reader(**kwargs))


def test_one_sided_book_only_prices_observed_side():
    assert read_order_quote("testnet",ACCOUNT,"sell","XLM",TOKEN,getter=reader(asks=False)).ratio==(1,3)
    with pytest.raises(WalletOperationError):
        read_order_quote("testnet",ACCOUNT,"buy","XLM",TOKEN,getter=reader(asks=False))


def test_depth_fallback_replaces_empty_or_failed_sdk_without_inventing_levels():
    pair=(Asset.native(),Asset("USDC",ISSUER))
    def failure():
        raise RuntimeError("SDK unavailable")
    for sdk in (lambda:book_payload(bids=False,asks=False),failure,lambda:{"bad":"book"}):
        payload,source,observed=read_depth_with_fallback("testnet",pair,sdk,getter=reader())
        assert payload==book_payload() and source=="Verified direct order book"
    payload,source,observed=read_depth_with_fallback("testnet",pair,lambda:book_payload(bids=False,asks=False),
        getter=reader(bids=False,asks=False))
    assert payload["bids"]==payload["asks"]==[] and source=="Verified direct order book"
    with pytest.raises(WalletOperationError):
        read_depth_with_fallback("testnet",pair,failure,getter=reader(fail=True))
    payload,source,observed=read_depth_with_fallback("testnet",pair,lambda:book_payload(asks=False),getter=reader(fail=True))
    assert payload["bids"] and payload["asks"]==[] and "direct fallback unavailable" in source


@pytest.mark.parametrize("side,op_name,bound",[
    ("buy","PathPaymentStrictReceive",Decimal("20.1")),
    ("sell","PathPaymentStrictSend",Decimal("19.9")),
])
def test_market_conversion_signed_exact_atomic_bound(side,op_name,bound):
    intent=market_intent(quote(side),"10",50)
    assert intent.quote_bound==bound
    prepared=prepare_market(intent,getter=provider())
    verify_market_intent(prepared,intent)
    session=SessionSigner(KEY,"testnet",ACCOUNT)
    raw=session.sign_market(prepared,intent)
    signed=TransactionEnvelope.from_xdr(raw,Network.TESTNET_NETWORK_PASSPHRASE)
    assert signed.hash_hex()==prepared.tx_hash and len(signed.signatures)==1
    KEY.verify(signed.hash(),signed.signatures[0].signature)
    op,=signed.transaction.operations
    assert type(op).__name__==op_name and op.destination.account_id==ACCOUNT and not op.path
    assert prepared.expires<=intent.deadline
    if side=="buy":
        assert Decimal(op.send_max)==bound and Decimal(op.dest_amount)==Decimal(10)
        assert not op.send_asset.is_native() and op.dest_asset.is_native()
    else:
        assert Decimal(op.dest_min)==bound and Decimal(op.send_amount)==Decimal(10)
        assert op.send_asset.is_native() and not op.dest_asset.is_native()
    with pytest.raises(WalletOperationError):
        session.sign_market(prepared,replace(intent,quote_bound=Decimal("99")))
    with pytest.raises(WalletOperationError):
        session.sign_market(prepared,market_intent(quote("buy" if side=="sell" else "sell"),"10",50))
    with pytest.raises(WalletOperationError):
        session.sign_reviewed(prepared,side)
    session.revoke()
    with pytest.raises(WalletOperationError):
        session.sign_market(prepared,intent)


def test_market_quote_rounding_is_user_protective_and_amount_precision():
    buy=market_intent(quote("buy",ratio=(1,3)),"1",50)
    sell=market_intent(quote("sell",ratio=(1,3)),"1",50)
    assert buy.quote_bound==Decimal("0.3350000")
    assert sell.quote_bound==Decimal("0.3316667")
    with pytest.raises(WalletOperationError):
        market_intent(quote("buy",ratio=(1,2**31-1)),"0.0000001")
    small=market_intent(quote("buy",ratio=(2,1)),"0.0000001")
    p=prepare_market(small,getter=provider())
    verify_market_intent(p,small)


def test_market_rejects_stale_terms_funding_and_mainnet_gate(monkeypatch):
    q=quote()
    old=q.observed_at-timedelta(seconds=31)
    for invalid in (replace(q,observed_at=old),replace(q,ledger_closed_at=old),replace(q,ratio=(1,0)),replace(q,side="hold")):
        with pytest.raises(WalletOperationError):
            market_intent(invalid,"10")
    with pytest.raises(WalletOperationError):
        market_intent(q,"10",101)
    with pytest.raises(WalletOperationError,match="Insufficient"):
        prepare_market(market_intent(q,"10"),getter=provider(usdc="1"))
    m=market_intent(quote(network="mainnet"),"10")
    row,reserve,fee=({"sequence":"10","subentry_count":2,"num_sponsoring":0,"num_sponsored":0,
        "balances":[dict(native(),balance="100",selling_liabilities="0"),
                    dict(issued(),balance="100",limit="1000",is_authorized=True,selling_liabilities="0",buying_liabilities="0")]},Decimal(".5"),100)
    p=prepare_market(m,context_reader=lambda *args:(row,reserve,fee))
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    main=SessionSigner(KEY,"mainnet",ACCOUNT)
    with pytest.raises(WalletOperationError,match="opt-in"):
        main.sign_market(p,m)
    monkeypatch.setenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS","1")
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_BOT",raising=False)
    assert main.sign_market(p,m)


@pytest.mark.parametrize("side",["buy","sell"])
def test_one_click_market_dialog_no_xdr_and_journal(monkeypatch,tmp_path,side):
    app=QApplication.instance() or QApplication([])
    signer=SessionSigner(KEY,"testnet",ACCOUNT)
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,signing_session=signer,
        bot=SimpleNamespace(refresh_public_records=lambda:None),offline=False)
    journal=module.PendingOperationJournal(QSettings(str(tmp_path/"market.ini"),QSettings.IniFormat))
    monkeypatch.setattr(module,"PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(module,"prepare_market",lambda intent:prepare_market(intent,getter=provider()))
    monkeypatch.setattr("src.modules.engine.session_signing.verify_local_submission",lambda p,**kw:None)
    posts=[]
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",lambda prepared,raw,**kw:(kw["before_post"](),posts.append((prepared,raw))))
    monkeypatch.setattr(module,"observe_execution",lambda *args:None)
    monkeypatch.setattr(QMessageBox,"question",lambda *args:pytest.fail("No second confirmation"))
    intent=market_intent(quote(side),"10")
    dialog=module.WalletOperationDialog(None,controller,side,first="XLM",second=TOKEN,quantity="10",
        market_order=intent,auto_place=True)
    pump(app,lambda:not dialog.busy and dialog.attempted)
    assert len(posts)==1 and dialog.copy.isHidden() and dialog.signed.isHidden()
    assert journal.intent_for(dialog.key,posts[0][0].tx_hash)["kind"]=="market_"+side
    assert dialog.key in journal
    dialog._prepare();dialog._submit_local();dialog._submit()
    assert len(posts)==1
    dialog.close()


def test_ticket_selects_market_and_current_manual_limit(workspace,monkeypatch):
    from src.modules.frames import dex_terminal_panels as panels
    app,window=workspace
    window.open_account(snapshot(ACCOUNT,"testnet"),signing_session=SessionSigner(KEY,"testnet",ACCOUNT))
    window.offline=False
    pair=(Asset.native(),Asset("USDC",ISSUER))
    view=panels.OrderTicket(None,window,window.bot)
    monkeypatch.setattr(panels,"read_order_quote",lambda *args:quote(args[2],(2,3) if args[2]=="buy" else (1,3)))
    view.set_market(pair)
    view.quantity.setText("10")
    view.current_price.click()
    pump(app,lambda:view.price.text()=="2/3")
    assert view.review.text()=="Place limit buy" and view.review.isEnabled()
    view.set_side("sell")
    assert not view.price.text()
    view.price.setText("0.25")
    assert view.review.isEnabled()
    view.order_type.setCurrentIndex(1)
    pump(app,lambda:view.order_quote is not None)
    assert view.price.isHidden() and not view.slippage.isHidden()
    assert view.review.text()=="Place market sell" and view.review.isEnabled()
    assert "Min receive" in view.estimate.text()
    calls=[]
    class Dialog(QDialog):
        def __init__(self,parent,controller,kind,**kwargs):
            super().__init__(parent)
            calls.append((kind,kwargs))
            self.attempted=False
            self.status=SimpleNamespace(text=lambda:"No test submission")
        def exec(self):
            return QDialog.Rejected
    monkeypatch.setattr(module,"WalletOperationDialog",Dialog)
    view.review.click()
    assert calls[0][0]=="sell" and isinstance(calls[0][1]["market_order"],type(market_intent(quote(),"10")))
    assert calls[0][1]["market_order"].price.ratio==(1,3)
    assert "limit_price" not in calls[0][1]
    view.order_quote=replace(view.order_quote,observed_at=datetime.now(timezone.utc)-timedelta(seconds=40))
    view.refresh_ticket()
    assert not view.review.isEnabled()
    assert "expired" in view.quote_status.text()
    window.offline=True
    view.close()


def test_orderbook_gui_recovers_empty_sdk_with_verified_depth(workspace,monkeypatch):
    from src.modules.frames import orderbook_frame as book
    app,window=workspace
    window.open_account(snapshot(ACCOUNT,"testnet"),signing_session=SessionSigner(KEY,"testnet",ACCOUNT))
    window.offline=True
    pair=(Asset.native(),Asset("USDC",ISSUER))
    frame=book.OrderBookFrame(None,window,embedded=True)
    frame.set_market(pair)
    assert frame.bids_table.rowCount()==0 and frame.asks_table.rowCount()==0
    window.offline=False
    original=read_depth_with_fallback
    monkeypatch.setattr(book,"read_depth_with_fallback",
        lambda network,pair,sdk:original(network,pair,lambda:book_payload(bids=False,asks=False),getter=reader()))
    frame._fetch_orderbook()
    pump(app,lambda:frame.bids_table.rowCount()==1 and frame.asks_table.rowCount()==1)
    assert "Best bid" in frame.bid_label.text() and "Best ask" in frame.ask_label.text()
    assert "Verified direct order book" in frame.status_label.text()
    window.offline=True
    frame.close()


def test_market_revocation_at_fresh_preflight_blocks_post(monkeypatch,tmp_path):
    app=QApplication.instance() or QApplication([])
    signer=SessionSigner(KEY,"testnet",ACCOUNT)
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,signing_session=signer,bot=object(),offline=False)
    journal=module.PendingOperationJournal(QSettings(str(tmp_path/"revoked.ini"),QSettings.IniFormat))
    monkeypatch.setattr(module,"PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(module,"prepare_market",lambda intent:prepare_market(intent,getter=provider()))
    monkeypatch.setattr("src.modules.engine.session_signing.verify_local_submission",lambda p,**kw:signer.revoke())
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",lambda *args,**kw:pytest.fail("Unauthorized POST"))
    dialog=module.WalletOperationDialog(None,controller,"buy",first="XLM",second=TOKEN,quantity="10",
        market_order=market_intent(quote(),"10"),auto_place=True)
    pump(app,lambda:not dialog.busy and dialog.attempted)
    assert dialog.key in journal and not signer.permits(*dialog.key)
    dialog.close()
