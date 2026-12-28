"""Shared exact atomic wallet conversion for manual Market and authorized bots."""
from decimal import Decimal, InvalidOperation
from time import time

import requests
from stellar_sdk import Account, TransactionBuilder, TransactionEnvelope

from stellarbot_app.dex_orders import _funding, _pair
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError, amount, _context, _finish

MAX_FEE=100_000
CONVERSION_SECONDS=30


def prepare_atomic_conversion(network,account,side,base,quote,quantity,quote_bound,deadline,summary,
                              *,getter=None,context_reader=None):
    if network not in PASSPHRASES or side not in ("BUY","SELL"):
        raise WalletOperationError("Unsupported direct conversion.")
    b,q=_pair(account,base,quote)
    qty,bound=amount(format(quantity,"f")),amount(format(quote_bound,"f"))
    getter=requests.get if getter is None else getter
    reader=_context if context_reader is None else context_reader
    row,reserve,fee=reader(network,account,getter)
    source,dest=(q,b) if side=="BUY" else (b,q)
    spend,receive=(bound,qty) if side=="BUY" else (qty,bound)
    _funding(row,reserve,fee,source,dest,spend,receive,False)
    expires=min(int(time())+CONVERSION_SECONDS,deadline)
    if expires<=int(time())+5:
        raise WalletOperationError("Not enough time remains in this authorization.")
    builder=TransactionBuilder(Account(account,int(row["sequence"])),PASSPHRASES[network],base_fee=fee)
    builder.add_time_bounds(0,expires)
    if side=="BUY":
        builder.append_path_payment_strict_receive_op(account,source,format(spend,"f"),dest,format(receive,"f"),[])
    else:
        builder.append_path_payment_strict_send_op(account,source,format(spend,"f"),dest,format(receive,"f"),[])
    return _finish(builder,network,account,expires,summary)


def verify_atomic_conversion(prepared,network,account,side,base,quote,quantity,quote_bound,deadline):
    """Compare every relevant field; no arbitrary recipient, path, or resting offer."""
    try:
        b,q=_pair(account,base,quote)
        qty,bound=amount(format(quantity,"f")),amount(format(quote_bound,"f"))
        envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[network])
        t=envelope.transaction
        bounds=t.preconditions.time_bounds
        if (prepared.network!=network or prepared.account!=account or envelope.hash_hex()!=prepared.tx_hash
                or envelope.signatures or t.source.account_id!=account or t.source.account_muxed_id is not None
                or len(t.operations)!=1 or not 100<=t.fee<=MAX_FEE or bounds is None
                or bounds.min_time!=0 or bounds.max_time!=prepared.expires
                or not int(time())<prepared.expires<=min(int(time())+CONVERSION_SECONDS,deadline)):
            raise ValueError
        op=t.operations[0]
        if (op.source is not None or op.path or op.destination.account_id!=account
                or op.destination.account_muxed_id is not None):
            raise ValueError
        if side=="BUY":
            valid=(type(op).__name__=="PathPaymentStrictReceive" and op.send_asset==q
                   and op.dest_asset==b and Decimal(op.send_max)==bound and Decimal(op.dest_amount)==qty)
        elif side=="SELL":
            valid=(type(op).__name__=="PathPaymentStrictSend" and op.send_asset==b
                   and op.dest_asset==q and Decimal(op.send_amount)==qty and Decimal(op.dest_min)==bound)
        else:
            valid=False
        if not valid:
            raise ValueError
    except (ValueError,AttributeError,TypeError,InvalidOperation,KeyError):
        raise WalletOperationError("The conversion differs from the authorized intent.") from None
