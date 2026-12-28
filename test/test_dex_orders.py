import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from stellar_sdk import Keypair, TransactionEnvelope, ManageBuyOffer, ManageSellOffer
from stellarbot_app.dex_orders import parse_offer, prepare_limit, prepare_amend, prepare_cancel
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError, validate_signed

KEY = Keypair.from_raw_ed25519_seed(bytes(32))
ACCOUNT = KEY.public_key
ISSUER = Keypair.from_raw_ed25519_seed(bytes([1])*32).public_key
TOKEN = "USDC:"+ISSUER

def native():
    return {"asset_type":"native"}

def issued():
    return {"asset_type":"credit_alphanum4","asset_code":"USDC","asset_issuer":ISSUER}

def offer():
    return {"id":"42","seller":ACCOUNT,"selling":native(),"buying":issued(),"amount":"10",
            "price_r":{"n":1,"d":5},"last_modified_ledger":100}

class Response:
    status_code=200
    def __init__(self,payload):
        self.payload=payload
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def iter_content(self,*args):
        yield json.dumps(self.payload).encode()

def provider(*, xlm="100", usdc="100", authorized=True, cap="1000", liabilities="0", changed=False):
    def get(url,**kwargs):
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["testnet"]})
        if url.endswith("/"+ACCOUNT):
            return Response({"account_id":ACCOUNT,"sequence":"10","subentry_count":2,"num_sponsoring":0,"num_sponsored":0,
                "balances":[dict(native(),balance=xlm,selling_liabilities="0",buying_liabilities="0"),
                            dict(issued(),balance=usdc,selling_liabilities=liabilities,buying_liabilities="0",limit=cap,is_authorized=authorized)]})
        if url.endswith("/ledgers"):
            return Response({"_embedded":{"records":[{"closed_at":datetime.now(timezone.utc).isoformat(),"base_reserve_in_stroops":5000000,"base_fee_in_stroops":100}]}})
        if url.endswith("/offers/42"):
            return Response(dict(offer(),amount="9") if changed else offer())
        raise AssertionError(url)
    return get

def operation(prepared):
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES["testnet"])
    assert not envelope.signatures and len(envelope.transaction.operations)==1
    return envelope.transaction.operations[0]

@pytest.mark.parametrize("side, cls",[("buy",ManageBuyOffer),("sell",ManageSellOffer)])
def test_limit_xdr(side,cls):
    prepared=prepare_limit("testnet",ACCOUNT,side,"XLM",TOKEN,"10","0.2",getter=provider())
    op=operation(prepared)
    assert isinstance(op,cls) and Decimal(op.amount)==Decimal("10") and op.price.n==1 and op.price.d==5 and op.offer_id==0
    assert op.selling.is_native()==(side=="sell")
    assert op.buying.is_native()==(side=="buy")
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES["testnet"])
    envelope.sign(KEY)
    assert validate_signed(prepared,envelope.to_xdr())==envelope.to_xdr()
    assert ISSUER in prepared.summary

@pytest.mark.parametrize("kwargs",[{"usdc":"1"},{"xlm":"1"},{"authorized":False},{"liabilities":"99"}])
def test_funding_failures(kwargs):
    with pytest.raises(WalletOperationError):
        prepare_limit("testnet",ACCOUNT,"buy","XLM",TOKEN,"10","0.2",getter=provider(**kwargs))

def test_sell_receiving_capacity():
    with pytest.raises(WalletOperationError):
        prepare_limit("testnet",ACCOUNT,"sell","XLM",TOKEN,"10","0.2",getter=provider(cap="101"))

@pytest.mark.parametrize("side,base,quote,qty,price",[
    ("market","XLM",TOKEN,"10","0.2"),("buy","XLM","XLM","10","0.2"),
    ("buy","XLM",TOKEN,"0","0.2"),("buy","XLM",TOKEN,"10","0"),
    ("buy","XLM",TOKEN,"922337203685","10"),
])
def test_invalid_order_inputs(side,base,quote,qty,price):
    with pytest.raises(WalletOperationError):
        prepare_limit("testnet",ACCOUNT,side,base,quote,qty,price,getter=provider())

def test_edit_and_cancel_existing():
    selected=parse_offer(offer(),ACCOUNT)
    amend=operation(prepare_amend("testnet",ACCOUNT,selected,"3","0.25",getter=provider()))
    assert isinstance(amend,ManageSellOffer) and amend.offer_id==42 and Decimal(amend.amount)==3 and amend.price.d==4
    cancel=operation(prepare_cancel("testnet",ACCOUNT,selected,getter=provider()))
    assert Decimal(cancel.amount)==0 and cancel.offer_id==42 and cancel.selling.is_native() and cancel.price.d==5

def test_mismatched_or_changed_offer():
    with pytest.raises(WalletOperationError):
        parse_offer(dict(offer(),seller=ISSUER),ACCOUNT)
    with pytest.raises(WalletOperationError):
        parse_offer(dict(offer(),price_r={"n":1,"d":0}),ACCOUNT)
    selected=parse_offer(offer(),ACCOUNT)
    for fn,args in [(prepare_cancel,()),(prepare_amend,("1","0.2"))]:
        with pytest.raises(WalletOperationError,match="changed"):
            fn("testnet",ACCOUNT,selected,*args,getter=provider(changed=True))

def test_dialog_limit_and_cancel_fields():
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
    app=QApplication.instance() or QApplication([])
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,bot=object(),offline=True)
    dialog=WalletOperationDialog(None,controller,"buy",first="XLM",second=TOKEN)
    assert dialog.fields["first"].isReadOnly() and dialog.fields["second"].text()==TOKEN
    assert not dialog.prepare.isEnabled()
    dialog.close()
    cancel=WalletOperationDialog(None,controller,"cancel",selected_offer=parse_offer(offer(),ACCOUNT))
    assert cancel.fields=={} and cancel.windowTitle()=="Cancel offer"
    cancel.close()


def test_terminal_switches_depth_to_exact_active_market():
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from stellar_sdk import Asset
    from src.modules.frames.charts import Charts
    from stellarbot_app.market_labels import pair_key
    import pandas as pd
    app=QApplication.instance() or QApplication([])
    first=(Asset.native(),Asset("USDC",ISSUER))
    second=(Asset.native(),Asset("USDC",ACCOUNT))
    bot=SimpleNamespace(server=object(),_create_trading_pairs=lambda:[first,second])
    ctl=SimpleNamespace(bot=bot,offline=True,network="testnet",account_id=ACCOUNT)
    view=Charts(None,ctl)
    assert view.depth.pair_selector.currentData()==first
    view.assets_combobox2.setCurrentIndex(1)
    view.add_chart()
    assert view.depth.pair_selector.currentData()==second
    assert ACCOUNT in view.market_metric.toolTip()
    assert ACCOUNT not in view.market_metric.text()
    view._evidence[pair_key(second)]=pd.DataFrame({"Open":[1,2],"Close":[2,3]})
    view._update_metrics()
    assert "3" in view.close_metric.text() and "+200.00%" in view.change_metric.text()
    view.notebook.setCurrentIndex(0)
    assert view.depth.pair_selector.currentData()==first and "—" in view.close_metric.text()
    assert view.depth.status_label.text().startswith("Offline")
    view.close()


@pytest.mark.parametrize("side,cls",[("buy",ManageBuyOffer),("sell",ManageSellOffer)])
def test_one_click_local_limit_order(side,cls,monkeypatch,tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.modules.engine.session_signing import SessionSigner
    from src.modules.frames import wallet_operation_dialog as module
    from test_original_workspace import pump
    app=QApplication.instance() or QApplication([])
    calls=[]
    signer=SessionSigner(KEY,"testnet",ACCOUNT)
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,signing_session=signer,
        bot=SimpleNamespace(refresh_public_records=lambda:None),offline=False)
    journal=module.PendingOperationJournal(QSettings(str(tmp_path/"direct.ini"),QSettings.IniFormat))
    journal_type=type(journal)
    monkeypatch.setattr(module,"PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(module,"prepare_limit",lambda *args:prepare_limit(*args,getter=provider()))
    monkeypatch.setattr("src.modules.engine.session_signing.verify_local_submission",lambda prepared,**kw:None)
    def post(prepared,raw,*,before_post,**kwargs):
        before_post()
        assert journal[("testnet",ACCOUNT)]==(prepared.tx_hash,prepared.expires)
        signed=TransactionEnvelope.from_xdr(raw,PASSPHRASES["testnet"])
        assert signed.hash_hex()==prepared.tx_hash
        assert len(signed.signatures)==1
        KEY.verify(signed.hash(),signed.signatures[0].signature)
        op,=signed.transaction.operations
        assert isinstance(op,cls) and Decimal(op.amount)==10 and op.price.n==1 and op.price.d==5
        calls.append(prepared.tx_hash)
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",post)
    monkeypatch.setattr(module,"observe_execution",lambda *args:None)
    monkeypatch.setattr(QMessageBox,"question",lambda *args:pytest.fail("Unexpected second confirmation"))
    dialog=module.WalletOperationDialog(None,controller,side,first="XLM",second=TOKEN,
        quantity="10",limit_price="0.2",auto_place=True)
    dialog.show()
    assert dialog.copy.isHidden() and dialog.signed.isHidden() and dialog.submit.isHidden()
    assert dialog.local_submit.isHidden()
    pump(app,lambda:not dialog.busy and dialog.attempted)
    assert len(calls)==1 and journal.intent(dialog.key)=="SUBMISSION_REQUESTED"
    assert "do not submit" in dialog.status.text()
    assert not dialog.prepare.isEnabled() and dialog.check.isEnabled()
    dialog._prepare();dialog._submit_local();dialog._submit();dialog._copy()
    assert len(calls)==1
    assert not dialog.signed.toPlainText()
    # Second process must reject even an identical hash, not just a different one.
    journal2=journal_type(QSettings(str(tmp_path/"direct.ini"),QSettings.IniFormat))
    with pytest.raises(WalletOperationError,match="already pending"):
        journal2.reserve_direct_order(dialog.key,dialog.prepared,side)
    dialog.close()


@pytest.mark.parametrize("case",["no_signer","mainnet_disabled","revoke_prepare","replace_prepare","revoke_preflight","insufficient","wrong_terms"])
def test_direct_limit_fail_closed(case,monkeypatch,tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.engine.session_signing import SessionSigner
    from src.modules.frames import wallet_operation_dialog as module
    from test_original_workspace import pump
    app=QApplication.instance() or QApplication([])
    network="mainnet" if case=="mainnet_disabled" else "testnet"
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    signer=SessionSigner(KEY,network,ACCOUNT)
    controller=SimpleNamespace(network=network,account_id=ACCOUNT,
        signing_session=None if case=="no_signer" else signer,bot=object(),offline=False)
    journal=module.PendingOperationJournal(QSettings(str(tmp_path/"direct.ini"),QSettings.IniFormat))
    monkeypatch.setattr(module,"PendingOperationJournal",lambda:journal)
    preparations=[]
    def prepare(*args):
        preparations.append(args)
        if case=="revoke_prepare":
            signer.revoke()
        elif case=="replace_prepare":
            controller.signing_session=SessionSigner(KEY,network,ACCOUNT)
        if case=="wrong_terms":
            args=(*args[:-2],"11",args[-1])
        return prepare_limit(*args,getter=provider(usdc="0" if case=="insufficient" else "100"))
    monkeypatch.setattr(module,"prepare_limit",prepare)
    def verify(prepared,**kw):
        if case=="revoke_preflight":
            signer.revoke()
    monkeypatch.setattr("src.modules.engine.session_signing.verify_local_submission",verify)
    calls=[]
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",lambda *args,**kw:(kw["before_post"](),calls.append(args)))
    monkeypatch.setattr(module,"observe_execution",lambda *args:None)
    dialog=module.WalletOperationDialog(None,controller,"buy",first="XLM",second=TOKEN,
         quantity="10",limit_price="0.2",auto_place=True)
    pump(app,lambda:not dialog.busy)
    assert not calls
    assert len(preparations)==(0 if case in ("no_signer","mainnet_disabled") else 1)
    assert (dialog.key in journal)==(case=="revoke_preflight")
    assert dialog.signed.isHidden() and dialog.copy.isHidden()
    dialog.close()


def test_standalone_place_click_confirmed_on_ledger_not_fill(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from src.modules.engine.session_signing import SessionSigner
    from src.modules.frames import wallet_operation_dialog as module
    from stellarbot_app.execution_monitor import ExecutionEvidence
    from test_original_workspace import pump
    app=QApplication.instance() or QApplication([])
    calls=[]
    refresh=[]
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,
        signing_session=SessionSigner(KEY,"testnet",ACCOUNT),
        bot=SimpleNamespace(refresh_public_records=lambda:refresh.append(True)),offline=False)
    journal=module.PendingOperationJournal(QSettings(str(tmp_path/"standalone.ini"),QSettings.IniFormat))
    monkeypatch.setattr(module,"PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(module,"prepare_limit",lambda *args:prepare_limit(*args,getter=provider()))
    monkeypatch.setattr("src.modules.engine.session_signing.verify_local_submission",lambda *args,**kw:None)
    monkeypatch.setattr("src.modules.engine.session_signing._submit_verified_signed",lambda prepared,raw,**kw:(kw["before_post"](),calls.append(prepared.tx_hash)))
    def confirmed(network,account,digest,expires):
        stamp=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,digest,expires,"CONFIRMED",stamp,100,stamp,1,100)
    monkeypatch.setattr(module,"observe_execution",confirmed)
    dialog=module.WalletOperationDialog(None,controller,"sell",first="XLM",second=TOKEN)
    dialog.show()
    assert not calls and not dialog.busy
    dialog.fields["quantity"].setText("10")
    dialog.fields["price"].setText("0.2")
    dialog.prepare.click()
    pump(app,lambda:bool(refresh) and not dialog.busy)
    assert len(calls)==1 and dialog.key not in journal
    assert journal.evidence(dialog.key,calls[0]).state=="CONFIRMED"
    assert "not a fill confirmation" in dialog.status.text()
    assert not dialog.prepare.isEnabled()
    dialog.close()
