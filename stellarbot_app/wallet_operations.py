"""Explicit wallet-authorized Stellar Classic operations; no seed custody."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from time import time, monotonic
from datetime import datetime, timezone
import json
import os
import re

import requests
from stellar_sdk import Account, Asset, LiquidityPoolAsset, Network, Price, TransactionBuilder, TransactionEnvelope

from stellarbot_app.public_account import HORIZON, valid_account

PASSPHRASES = {"mainnet": Network.PUBLIC_NETWORK_PASSPHRASE,
               "testnet": Network.TESTNET_NETWORK_PASSPHRASE}
MAX_AMOUNT = Decimal("922337203685.4775807")
MAX_BODY = 2_000_000
TIMEOUT = 600


class WalletOperationError(ValueError):
    """Sanitized validation or provider error."""


@dataclass(frozen=True)
class PreparedOperation:
    network: str
    account: str
    xdr: str
    tx_hash: str
    expires: int
    summary: str


def amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,7})?", value):
        raise WalletOperationError("Enter a positive amount with at most seven decimal places.")
    number = Decimal(value)
    if not 0 < number <= MAX_AMOUNT:
        raise WalletOperationError("Amount outside Stellar's supported range.")
    return number


def asset(code, issuer=""):
    if code == "XLM" and not issuer:
        return Asset.native()
    if not isinstance(code,str) or not re.fullmatch(r"[A-Za-z0-9]{1,12}",code) or not valid_account(issuer):
        raise WalletOperationError("Enter an exact asset code and valid public issuer, or native XLM.")
    return Asset(code,issuer)


def asset_text(value):
    return value.code if value.is_native() else f"{value.code}:{value.issuer}"


def parse_asset(value):
    if value == "XLM":
        return Asset.native()
    if not isinstance(value,str) or value.count(":") != 1:
        raise WalletOperationError("Use XLM or CODE:PUBLIC_ISSUER.")
    return asset(*value.split(":"))


def _response(method, network, path, *, getter, poster=None, params=None, data=None):
    if network not in HORIZON:
        raise WalletOperationError("Unsupported network.")
    try:
        fn = getter if method == "GET" else poster
        kwargs = {"timeout": (5,15), "allow_redirects": False, "stream": True}
        if method == "GET":
            kwargs["params"] = params
        else:
            kwargs["data"] = data
        deadline=monotonic()+25
        with fn(HORIZON[network]+path, **kwargs) as response:
            raw = bytearray()
            for piece in response.iter_content(16384):
                if len(raw)+len(piece)>MAX_BODY or monotonic()>deadline:
                    raise WalletOperationError("Provider response too large.")
                raw.extend(piece)
            if response.status_code != 200:
                return response.status_code, {}
            value = json.loads(raw)
            if not isinstance(value,dict):
                raise WalletOperationError("Invalid provider response.")
            return response.status_code,value
    except WalletOperationError:
        raise
    except (requests.RequestException, ValueError, TypeError, OSError):
        raise WalletOperationError("Provider request unavailable.") from None


def _get(network,path,getter,params=None):
    status, data = _response("GET",network,path,getter=getter,params=params)
    if status != 200:
        raise WalletOperationError("Required Horizon observation unavailable.")
    return data


def _integer(value):
    if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=20:
        value=int(value)
    if type(value) is not int or value<0:
        raise WalletOperationError("Invalid account or ledger integer.")
    return value


def _decimal(value):
    try:
        if not isinstance(value,str) or len(value)>32:
            raise ValueError
        result=Decimal(value)
        if not result.is_finite() or result<0 or result.as_tuple().exponent < -7:
            raise ValueError
        return result
    except (InvalidOperation,ValueError):
        raise WalletOperationError("Invalid account balance or liability.") from None


def _account(network,account,getter):
    row=_get(network,"/accounts/"+account,getter)
    if row.get("account_id")!=account or not isinstance(row.get("balances"),list):
        raise WalletOperationError("Horizon account identity mismatch.")
    return row


def _context(network,account,getter):
    if network not in PASSPHRASES or not valid_account(account):
        raise WalletOperationError("Invalid account or network.")
    if _get(network,"/",getter).get("network_passphrase")!=PASSPHRASES[network]:
        raise WalletOperationError("Horizon network mismatch.")
    row=_account(network,account,getter)
    records=_get(network,"/ledgers",getter,{"order":"desc","limit":1}).get("_embedded",{}).get("records",[])
    if not isinstance(records,list) or len(records)!=1 or not isinstance(records[0],dict):
        raise WalletOperationError("Latest ledger unavailable.")
    ledger=records[0]
    try:
        closed=datetime.fromisoformat(ledger["closed_at"].replace("Z","+00:00"))
        age=(datetime.now(timezone.utc)-closed).total_seconds()
        if not -5<=age<=120:
            raise ValueError
    except (KeyError,TypeError,AttributeError,ValueError):
        raise WalletOperationError("Ledger observation is stale or invalid.") from None
    reserve=Decimal(_integer(ledger.get("base_reserve_in_stroops")))/10_000_000
    fee=_integer(ledger.get("base_fee_in_stroops"))
    if reserve<=0 or not 100<=fee<=100_000:
        raise WalletOperationError("Ledger reserve or fee outside supported bounds.")
    return row,reserve,fee


def _row_for(row, value):
    for balance in row["balances"]:
        if not isinstance(balance,dict):
            raise WalletOperationError("Invalid balance record.")
        if value.is_native() and balance.get("asset_type")=="native":
            return balance
        if not value.is_native() and (balance.get("asset_code"),balance.get("asset_issuer"))==(value.code,value.issuer):
            return balance
    return None


def _native_available(row,reserve,extra_entries,fee_stroops):
    native=_row_for(row,Asset.native())
    if native is None:
        raise WalletOperationError("Native balance missing.")
    units=2+_integer(row.get("subentry_count"))+_integer(row.get("num_sponsoring"))-_integer(row.get("num_sponsored"))
    if units<0:
        raise WalletOperationError("Invalid reserve accounting.")
    return _decimal(native.get("balance"))-_decimal(native.get("selling_liabilities"))-reserve*(units+extra_entries)-Decimal(fee_stroops)/10_000_000


def _builder(network,account,row,fee):
    sequence=_integer(row.get("sequence"))
    if sequence>=2**63-1:
        raise WalletOperationError("Account sequence outside bounds.")
    expires=int(time())+TIMEOUT
    builder=TransactionBuilder(Account(account,sequence),PASSPHRASES[network],base_fee=fee)
    builder.add_time_bounds(0,expires)
    return builder,expires


def _finish(builder,network,account,expires,summary):
    envelope=builder.build()
    return PreparedOperation(network,account,envelope.to_xdr(),envelope.hash_hex(),expires,summary)


def prepare_trustline(network,account,code,issuer,limit,*,getter=None):
    getter=requests.get if getter is None else getter
    value=asset(code,issuer)
    if value.is_native() or value.issuer==account:
        raise WalletOperationError("Native XLM and self-issued assets do not need trustlines.")
    cap=amount(limit)
    row,reserve,fee=_context(network,account,getter)
    if _row_for(row,value) is not None:
        raise WalletOperationError("This exact trustline already exists.")
    issuing=_account(network,value.issuer,getter)
    if _native_available(row,reserve,1,fee)<0:
        raise WalletOperationError("Insufficient available XLM for the new reserve and fee.")
    builder,expires=_builder(network,account,row,fee)
    builder.append_change_trust_op(value,limit=str(cap))
    auth=issuing.get("flags",{}).get("auth_required")
    warning="Issuer authorization is required." if auth is True else "Issuer authorization and asset legitimacy remain the user's responsibility."
    return _finish(builder,network,account,expires,
        f"Add trustline: {asset_text(value)}\nLimit: {cap}\nAdditional reserve: {reserve} XLM\nMaximum fee: {Decimal(fee)/10_000_000} XLM\n{warning}")


def _price(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?",value):
        raise WalletOperationError("Enter a positive decimal price bound.")
    try:
        number=Decimal(value)
        if number<=0:
            raise ValueError
        result=Price.from_raw_price(number)
        if Decimal(result.n)!=number*result.d:
            raise ValueError
        return result
    except Exception:
        raise WalletOperationError("Price cannot be represented by Stellar.") from None


def prepare_pool(network,account,first,second,first_max,second_max,min_price,max_price,*,getter=None):
    getter=requests.get if getter is None else getter
    a,b=parse_asset(first),parse_asset(second)
    if a==b or any(not v.is_native() and v.issuer==account for v in (a,b)):
        raise WalletOperationError("Choose distinct assets not issued by this account.")
    ma,mb=amount(first_max),amount(second_max)
    lo,hi=_price(min_price),_price(max_price)
    if lo.n*hi.d>hi.n*lo.d:
        raise WalletOperationError("Minimum price exceeds maximum.")
    if not LiquidityPoolAsset.is_valid_lexicographic_order(a,b):
        a,b=b,a
        ma,mb=mb,ma
        lo,hi=Price(hi.d,hi.n),Price(lo.d,lo.n)
    pool=LiquidityPoolAsset(a,b)
    pool_id=pool.liquidity_pool_id
    row,reserve,fee=_context(network,account,getter)
    existing=any(r.get("asset_type")=="liquidity_pool_shares" and r.get("liquidity_pool_id")==pool_id
                 for r in row["balances"] if isinstance(r,dict))
    for value,maximum in ((a,ma),(b,mb)):
        if value.is_native():
            continue
        balance=_row_for(row,value)
        if balance is None or balance.get("is_authorized") is not True:
            raise WalletOperationError("Add and authorize both reserve-asset trustlines before depositing.")
        if _decimal(balance.get("balance"))-_decimal(balance.get("selling_liabilities"))<maximum:
            raise WalletOperationError("Insufficient available issued-asset balance.")
    operations=1 if existing else 2
    native_deposit=ma if a.is_native() else mb if b.is_native() else Decimal(0)
    added_entries=0 if existing else 2
    if _native_available(row,reserve,added_entries,operations*fee)<native_deposit:
        raise WalletOperationError("Insufficient available XLM for deposit, reserves and fees.")
    builder,expires=_builder(network,account,row,fee)
    if not existing:
        builder.append_change_trust_op(pool)
    builder.append_liquidity_pool_deposit_op(pool_id,str(ma),str(mb),lo,hi)
    return _finish(builder,network,account,expires,
        f"Create/join constant-product pool · 30 bps pool fee\nPool ID: {pool_id}\n"
        f"Canonical asset A: {asset_text(a)}\nMaximum A: {ma}\nCanonical asset B: {asset_text(b)}\nMaximum B: {mb}\n"
        f"Price bounds A/B: {lo.n}/{lo.d} – {hi.n}/{hi.d}\nAdditional reserve: {reserve*added_entries} XLM\n"
        f"Maximum network fee: {Decimal(operations*fee)/10_000_000} XLM\n"
        "A deposit may use less than the maximum amounts. Price divergence, asset issuer and liquidity risks apply.")


def validate_signed(prepared,signed_xdr):
    if int(time())>=prepared.expires:
        raise WalletOperationError("Prepared transaction expired. Review ledger status before preparing another.")
    if not isinstance(signed_xdr,str) or not 1<=len(signed_xdr)<=100_000:
        raise WalletOperationError("Paste the signed transaction XDR.")
    try:
        envelope=TransactionEnvelope.from_xdr(signed_xdr.strip(),PASSPHRASES[prepared.network])
        if envelope.hash_hex()!=prepared.tx_hash or not envelope.signatures:
            raise ValueError
    except Exception:
        raise WalletOperationError("Signed XDR does not match the exact prepared transaction or is unsigned.") from None
    return envelope.to_xdr()


def reconcile(network,tx_hash,*,expires=None,getter=None):
    if not isinstance(tx_hash,str) or not re.fullmatch(r"[0-9a-f]{64}",tx_hash):
        raise WalletOperationError("Invalid transaction hash.")
    getter=requests.get if getter is None else getter
    try:
        status,data=_response("GET",network,"/transactions/"+tx_hash,getter=getter)
        if status==200 and data.get("hash")==tx_hash and type(data.get("successful")) is bool and _integer(data.get("ledger"))>0:
            return "CONFIRMED" if data["successful"] else "FAILED_ON_LEDGER"
        if status==404 and expires is not None and int(time())>expires:
            if _get(network,"/",getter).get("network_passphrase")!=PASSPHRASES[network]:
                return "UNCONFIRMED"
            bounds=[]
            for order in ("asc","desc"):
                records=_get(network,"/ledgers",getter,{"order":order,"limit":1})["_embedded"]["records"]
                closed=datetime.fromisoformat(records[0]["closed_at"].replace("Z","+00:00"))
                bounds.append(int(closed.timestamp()))
            if bounds[0]<=expires-TIMEOUT and bounds[1]>expires:
                return "EXPIRED_NOT_FOUND"
    except (WalletOperationError,KeyError,IndexError,TypeError,ValueError,AttributeError):
        pass
    return "UNCONFIRMED"


def submit_signed(prepared,signed_xdr,*,getter=None,poster=None):
    if prepared.network=="mainnet" and os.environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS")!="1":
        raise WalletOperationError("Mainnet submission requires explicit application opt-in. External wallet submission remains available.")
    signed=validate_signed(prepared,signed_xdr)
    getter=requests.get if getter is None else getter
    poster=requests.post if poster is None else poster
    # A successful HTTP response is not used as sole settlement evidence.
    try:
        _response("POST",prepared.network,"/transactions",getter=getter,poster=poster,data={"tx":signed})
    except WalletOperationError:
        pass
    return reconcile(prepared.network,prepared.tx_hash,expires=prepared.expires,getter=getter)
