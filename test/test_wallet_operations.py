import requests
from datetime import datetime, timezone
import json
from decimal import Decimal

import pytest
from stellar_sdk import Keypair, Network, TransactionEnvelope

from stellarbot_app.wallet_operations import (
    WalletOperationError, prepare_pool, prepare_trustline, submit_signed, validate_signed,
)

USER=Keypair.from_raw_ed25519_seed(bytes([1])*32)
ISSUER=Keypair.from_raw_ed25519_seed(bytes([2])*32).public_key
NETWORK=Network.TESTNET_NETWORK_PASSPHRASE


class Response:
    def __init__(self, body,status=200):
        self.body=body
        self.status_code=status
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def iter_content(self,_size):
        yield json.dumps(self.body).encode()


def provider(*,native="20",credit=True,authorized=True):
    balances=[{"asset_type":"native","balance":native,"selling_liabilities":"0"}]
    if credit:
        balances.append({"asset_type":"credit_alphanum4","asset_code":"USDC","asset_issuer":ISSUER,
                         "balance":"10","selling_liabilities":"0","is_authorized":authorized})
    def get(url,**kwargs):
        assert url.startswith("https://horizon-testnet.stellar.org/")
        assert kwargs["allow_redirects"] is False
        if url.endswith("/"):
            return Response({"network_passphrase":NETWORK})
        if url.endswith("/ledgers"):
            return Response({"_embedded":{"records":[{"closed_at":datetime.now(timezone.utc).isoformat(),
                    "base_reserve_in_stroops":5000000,"base_fee_in_stroops":100}]}})
        if url.endswith(USER.public_key):
            return Response({"account_id":USER.public_key,"sequence":"123","subentry_count":int(credit),
                             "num_sponsoring":0,"num_sponsored":0,"balances":balances})
        if url.endswith(ISSUER):
            return Response({"account_id":ISSUER,"balances":[],"flags":{"auth_required":False}})
        return Response({},404)
    return get


def test_trustline_builds_exact_unsigned_operation_and_checks_reserve():
    prepared=prepare_trustline("testnet",USER.public_key,"USDC",ISSUER,"1000",getter=provider(credit=False))
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK)
    assert not envelope.signatures
    assert len(envelope.transaction.operations)==1
    assert envelope.transaction.operations[0].asset.issuer==ISSUER
    assert Decimal(envelope.transaction.operations[0].limit)==1000
    with pytest.raises(WalletOperationError):
        prepare_trustline("testnet",USER.public_key,"USDC",ISSUER,"1000",getter=provider(credit=False,native="1"))
    with pytest.raises(WalletOperationError):
        prepare_trustline("testnet",USER.public_key,"USDC",ISSUER,"1000",getter=provider())


def test_pool_canonical_order_and_atomic_operations():
    prepared=prepare_pool("testnet",USER.public_key,"USDC:"+ISSUER,"XLM","2","4","0.5","0.5",getter=provider())
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK)
    trust,deposit=envelope.transaction.operations
    assert trust.asset.asset_a.is_native()
    assert trust.asset.asset_b.issuer==ISSUER
    assert trust.asset.liquidity_pool_id==deposit.liquidity_pool_id
    assert Decimal(deposit.max_amount_a)==4 and Decimal(deposit.max_amount_b)==2
    assert deposit.min_price.n==2 and deposit.min_price.d==1
    with pytest.raises(WalletOperationError):
        prepare_pool("testnet",USER.public_key,"XLM","USDC:"+ISSUER,"4","2","2","2",getter=provider(authorized=False))
    with pytest.raises(WalletOperationError):
        prepare_pool("testnet",USER.public_key,"XLM","USDC:"+ISSUER,"20","2","10","10",getter=provider())


def test_only_identical_signed_envelope_can_submit_and_hash_is_reconciled():
    prepared=prepare_trustline("testnet",USER.public_key,"USDC",ISSUER,"1000",getter=provider(credit=False))
    envelope=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK)
    with pytest.raises(WalletOperationError):
        validate_signed(prepared,prepared.xdr)
    other=prepare_trustline("testnet",USER.public_key,"USDC",ISSUER,"2000",getter=provider(credit=False))
    changed=TransactionEnvelope.from_xdr(other.xdr,NETWORK)
    changed.sign(USER)
    with pytest.raises(WalletOperationError):
        validate_signed(prepared,changed.to_xdr())
    envelope.sign(USER)
    posts=[]
    def post(url,**kwargs):
        posts.append((url,kwargs))
        assert kwargs["data"]["tx"]==envelope.to_xdr()
        return Response({"hash":prepared.tx_hash})
    def get(url,**kwargs):
        return Response({"hash":prepared.tx_hash,"successful":True,"ledger":100})
    assert submit_signed(prepared,envelope.to_xdr(),getter=get,poster=post)=="CONFIRMED"
    assert len(posts)==1
    assert submit_signed(prepared,envelope.to_xdr(),getter=lambda *a,**kw:Response({},404),poster=post)=="UNCONFIRMED"


def test_pending_journal_survives_reopen_and_refuses_replacement(tmp_path):
    from PySide6.QtCore import QSettings
    from src.modules.frames.wallet_operation_dialog import PendingOperationJournal

    path=str(tmp_path/"wallet-operations.ini")
    key=("testnet",USER.public_key)
    expected=("a"*64,2000000000)
    first=PendingOperationJournal(QSettings(path,QSettings.Format.IniFormat))
    first[key]=expected
    reopened=PendingOperationJournal(QSettings(path,QSettings.Format.IniFormat))
    assert key in reopened and reopened[key]==expected
    with pytest.raises(WalletOperationError):
        reopened[key]=("b"*64,2000000001)
    reopened.pop(key)
    assert key not in first


def pool_provider(*,shares="5",balance="0",liabilities="0",authorized=True,maximum="100",include_pool=True,wrong_id=False):
    from stellar_sdk import Asset, LiquidityPoolAsset
    pool_id=LiquidityPoolAsset(Asset.native(),Asset("USDC",ISSUER)).liquidity_pool_id
    pool={"id":("0"*64 if wrong_id else pool_id),"type":"constant_product","fee_bp":30,
          "total_shares":"100","total_trustlines":"1","reserves":[
          {"asset":"native","amount":"1000"},{"asset":"USDC:"+ISSUER,"amount":"200"}]}
    rows=[{"asset_type":"native","balance":"100","selling_liabilities":"0"},
          {"asset_type":"credit_alphanum4","asset_code":"USDC","asset_issuer":ISSUER,
           "balance":balance,"selling_liabilities":liabilities,"buying_liabilities":"0",
           "limit":maximum,"is_authorized":authorized}]
    if include_pool:
        rows.append({"asset_type":"liquidity_pool_shares","liquidity_pool_id":pool_id,"balance":shares})
    fallback=provider()
    def get(url,**kwargs):
        if url.endswith(USER.public_key):
            return Response({"account_id":USER.public_key,"sequence":"123","subentry_count":3 if include_pool else 1,
                             "num_sponsoring":0,"num_sponsored":0,"balances":rows})
        if url.endswith("/liquidity_pools/"+pool_id):
            return Response(pool)
        if url.endswith("/liquidity_pools"):
            assert kwargs["params"]["limit"]==50
            return Response({"_embedded":{"records":[pool]}})
        return fallback(url,**kwargs)
    return pool_id,get


def test_discover_and_verify_canonical_pool_identity():
    from stellarbot_app.wallet_operations import discover_pools
    pool_id,get=pool_provider()
    pools=discover_pools("testnet","XLM","USDC:"+ISSUER,getter=get)
    assert len(pools)==1 and pools[0].pool_id==pool_id
    assert pools[0].first.is_native() and pools[0].second.issuer==ISSUER
    assert pools[0].reserve_a==1000 and pools[0].reserve_b==200
    with pytest.raises(WalletOperationError):
        discover_pools("testnet","EUR:"+ISSUER,getter=get)
    with pytest.raises(WalletOperationError):
        discover_pools("testnet",getter=pool_provider(wrong_id=True)[1])


def test_withdraw_exact_shares_and_minimums_and_reject_invalid_capacity():
    from stellarbot_app.wallet_operations import prepare_withdraw
    pool_id,get=pool_provider()
    prepared=prepare_withdraw("testnet",USER.public_key,pool_id,"5","49","9",getter=get)
    tx=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK)
    op,=tx.transaction.operations
    assert op.liquidity_pool_id==pool_id
    assert Decimal(op.amount)==5
    assert Decimal(op.min_amount_a)==49 and Decimal(op.min_amount_b)==9
    assert "estimated 50" in prepared.summary and "estimated 10" in prepared.summary
    for args,provider_kwargs in [
        (("6","49","9"),{}),
        (("5","51","9"),{}),
        (("5","49","9"),{"authorized":False}),
        (("5","49","9"),{"maximum":"5"}),
        (("5","49","9"),{"include_pool":False}),
    ]:
        with pytest.raises(WalletOperationError):
            prepare_withdraw("testnet",USER.public_key,pool_id,*args,getter=pool_provider(**provider_kwargs)[1])


def test_remove_unused_asset_and_pool_share_trustlines():
    from stellarbot_app.wallet_operations import prepare_remove_trustline, prepare_remove_pool_trustline
    pool_id,get=pool_provider(shares="0",include_pool=False)
    prepared=prepare_remove_trustline("testnet",USER.public_key,"USDC",ISSUER,getter=get)
    op,=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK).transaction.operations
    assert op.asset.issuer==ISSUER and Decimal(op.limit)==0
    for kw in ({"include_pool":False,"balance":"1"},{"include_pool":False,"liabilities":"1"},{"shares":"0"}):
        with pytest.raises(WalletOperationError):
            prepare_remove_trustline("testnet",USER.public_key,"USDC",ISSUER,getter=pool_provider(**kw)[1])
    pool_id,get=pool_provider(shares="0")
    prepared=prepare_remove_pool_trustline("testnet",USER.public_key,pool_id,getter=get)
    op,=TransactionEnvelope.from_xdr(prepared.xdr,NETWORK).transaction.operations
    assert op.asset.liquidity_pool_id==pool_id and Decimal(op.limit)==0
    with pytest.raises(WalletOperationError):
        prepare_remove_pool_trustline("testnet",USER.public_key,pool_id,getter=pool_provider()[1])


def test_pool_position_ownership_and_reserve_estimates_not_fake_profit():
    from src.modules.frames.liquidity_pool import ownership_percent, proportional, reserve_symbol
    pool={"my_shares":"5","total_shares":"100","reserves":[
        {"asset":"native","amount":"1000"},{"asset":"USDC:"+ISSUER,"amount":"200"}]}
    assert ownership_percent(pool)=="5.000000%"
    assert Decimal(proportional(pool,0))==50
    assert reserve_symbol(pool,0)=="XLM" and reserve_symbol(pool,1)=="USDC"
    assert ownership_percent(dict(pool,total_shares="0")) is None


def test_pool_discovery_table_preserves_exact_id_and_safe_selection(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.pool_discovery import PoolDiscovery
    from stellarbot_app.wallet_operations import discover_pools
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=QApplication.instance() or QApplication([])
    controller=SimpleNamespace(network="testnet",bot=object(),offline=False)
    pool_id,get=pool_provider()
    dialog=PoolDiscovery(None,controller)
    dialog._complete((discover_pools("testnet",getter=get),""),"")
    assert dialog.table.rowCount()==1
    item=dialog.table.item(0,0)
    assert item.text()=="XLM/USDC"
    assert item.data(Qt.ItemDataRole.UserRole)==pool_id
    assert ISSUER in item.toolTip()
    dialog.table.selectRow(0)
    assert dialog.deposit.isEnabled()
    controller.network="mainnet"
    dialog._selection()
    assert not dialog.deposit.isEnabled()
    dialog.close()
    app.processEvents()


def test_mandatory_get_retries_transport_failure_only(monkeypatch):
    import requests
    from stellarbot_app.wallet_operations import _get
    calls=[]
    def once(url,**kw):
        calls.append(kw["timeout"])
        if len(calls)==1:
            raise requests.ReadTimeout()
        return Response({"ready":True})
    assert _get("testnet","/accounts/example",once)=={"ready":True}
    assert len(calls)==2 and sum(calls[0])<=12 and sum(calls[1])<=25


@pytest.mark.parametrize("exc", [requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError])
def test_mandatory_get_deadline_and_attempt_cap(monkeypatch,exc):
    from stellarbot_app import wallet_operations as ops
    calls=[]
    now=[100.]
    monkeypatch.setattr(ops,"monotonic",lambda:now[0])
    def failure(*a,**kw):
        calls.append(kw["timeout"])
        now[0]+=sum(kw["timeout"])
        raise exc()
    with pytest.raises(WalletOperationError,match="unavailable"):
        ops._get("testnet","/accounts/example",failure)
    assert len(calls)==2 and now[0]<=125
    assert sum(sum(t) for t in calls)<=25


def test_get_does_not_retry_tls_rate_limit_or_malformed(monkeypatch):
    from stellarbot_app.wallet_operations import _get
    calls=[]
    for result in (requests.exceptions.SSLError(),Response({},429),Response(["not a dict"])):
        calls.clear()
        def read(*a,**kw):
            calls.append(1)
            if isinstance(result,Exception):
                raise result
            return result
        with pytest.raises(WalletOperationError):
            _get("testnet","/accounts/example",read)
        assert calls==[1]


def test_post_and_exact_hash_lookup_never_retry():
    from stellarbot_app.wallet_operations import _response
    calls=[]
    def failure(*a,**kw):
        calls.append(1)
        raise requests.exceptions.ReadTimeout()
    for method in ("POST","GET"):
        calls.clear()
        with pytest.raises(WalletOperationError):
            _response(method,"testnet","/transactions/example",getter=failure,poster=failure,
                      retry_observation=method=="POST")
        assert calls==[1]


def test_observation_does_not_restart_deadline(monkeypatch):
    from stellarbot_app import wallet_operations as ops
    now=[100.]
    monkeypatch.setattr(ops,"monotonic",lambda:now[0])
    calls=[]
    def late(*a,**kw):
        calls.append(1)
        now[0]=126.
        raise requests.exceptions.ReadTimeout()
    with pytest.raises(WalletOperationError):
        ops._get("testnet","/accounts/example",late)
    assert calls==[1]


def test_late_success_cannot_pass_observation_deadline(monkeypatch):
    from stellarbot_app import wallet_operations as ops
    now=[100.]
    monkeypatch.setattr(ops,"monotonic",lambda:now[0])
    calls=[]
    def late(*a,**kw):
        calls.append(1)
        now[0]=126.
        return Response({"ready":True})
    with pytest.raises(WalletOperationError,match="deadline"):
        ops._get("testnet","/accounts/example",late)
    assert calls==[1]
