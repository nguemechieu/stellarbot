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
