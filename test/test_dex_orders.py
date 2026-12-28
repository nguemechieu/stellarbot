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
