"""Wallet-authorized Stellar Classic limit offers and exact intent validation."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, localcontext
from fractions import Fraction
from time import time
import re

import requests
from stellar_sdk import Price, ManageBuyOffer, ManageSellOffer, TransactionEnvelope

from stellarbot_app.wallet_operations import (
    MAX_AMOUNT, PASSPHRASES, TIMEOUT, WalletOperationError, _builder, _context, _decimal, _finish,
    _get, _integer, _native_available, _price, _row_for, amount, asset,
    asset_text, parse_asset,
)

STROOP = Decimal("0.0000001")


@dataclass(frozen=True)
class Offer:
    offer_id: int
    seller: str
    selling: str
    buying: str
    amount: Decimal
    n: int
    d: int
    ledger: int


def _id(value):
    result = _integer(value)
    if not 0 < result < 2**63:
        raise WalletOperationError("Invalid offer ID.")
    return result


def _asset_from_row(row):
    if not isinstance(row, dict):
        raise WalletOperationError("Invalid offer asset.")
    kind = row.get("asset_type")
    if kind == "native":
        return "XLM"
    if kind not in ("credit_alphanum4", "credit_alphanum12"):
        raise WalletOperationError("Unsupported offer asset.")
    value = asset(row.get("asset_code"), row.get("asset_issuer"))
    if (len(value.code) <= 4) != (kind == "credit_alphanum4"):
        raise WalletOperationError("Offer asset type does not match its code.")
    return asset_text(value)


def parse_offer(row, account):
    if not isinstance(row, dict) or row.get("seller") != account:
        raise WalletOperationError("Offer does not belong to this account.")
    ratio = row.get("price_r")
    if not isinstance(ratio, dict):
        raise WalletOperationError("Exact offer price unavailable.")
    n, d = _integer(ratio.get("n")), _integer(ratio.get("d"))
    if not 0 < n < 2**31 or not 0 < d < 2**31:
        raise WalletOperationError("Invalid offer price.")
    selling, buying = _asset_from_row(row.get("selling")), _asset_from_row(row.get("buying"))
    quantity = _decimal(row.get("amount"))
    ledger = _integer(row.get("last_modified_ledger"))
    if selling == buying or not 0 < quantity <= MAX_AMOUNT or not ledger:
        raise WalletOperationError("Invalid offer observation.")
    return Offer(_id(row.get("id")), account, selling, buying, quantity, n, d, ledger)


def _fresh_offer(network, account, selected, getter):
    if not isinstance(selected, Offer) or selected.seller != account:
        raise WalletOperationError("Select an offer from the current account.")
    observed = parse_offer(_get(network, "/offers/" + str(selected.offer_id), getter), account)
    if observed != selected:
        raise WalletOperationError("Offer changed since selection. Refresh Active Offers.")
    return observed


def _pair(account, first, second):
    a, b = parse_asset(first), parse_asset(second)
    if a == b or any(not v.is_native() and v.issuer == account for v in (a,b)):
        raise WalletOperationError("Choose distinct assets not issued by this account.")
    return a, b



def order_price(value):
    """Support an explicit exact Horizon rational or a user's decimal limit."""
    if isinstance(value,str) and re.fullmatch(r"[0-9]{1,10}/[0-9]{1,10}",value):
        n,d=map(int,value.split("/"))
        if not 0<n<2**31 or not 0<d<2**31:
            raise WalletOperationError("Price ratio is outside Stellar's supported bounds.")
        exact=Fraction(n,d)
        return Price(exact.numerator,exact.denominator)
    return _price(value)


def _ceil_product(quantity, price):
    with localcontext() as ctx:
        ctx.prec = 60
        result = (quantity * price.n / price.d).quantize(STROOP, rounding=ROUND_CEILING)
    if result > MAX_AMOUNT:
        raise WalletOperationError("Order notional exceeds Stellar's amount range.")
    return result


def _funding(row, reserve, fee, selling, buying, spend, receive, new):
    # Amends intentionally do not credit the old offer's reserved liabilities.
    # This can reject valid replacements, but never assumes funds are released.
    native = _native_available(row, reserve, int(new), fee)
    required=spend if selling.is_native() else Decimal("0")
    if native < required:
        usable=max(Decimal("0"),native)
        reserve_note=" (including the potential new offer reserve)" if new else ""
        raise WalletOperationError(
            f"Insufficient available XLM: {usable:f} spendable after fees and reserves{reserve_note}; "
            f"{required:f} XLM required. Reduce quantity or fund XLM.")
    for value, needed, outgoing in ((selling, spend, True),(buying, receive, False)):
        if value.is_native():
            continue
        balance = _row_for(row, value)
        if balance is None or balance.get("is_authorized") is not True:
            direction="pay with" if outgoing else "receive"
            raise WalletOperationError(
                f"An authorized {value.code} trustline for issuer {value.issuer} is required to {direction} this asset.")
        held = _decimal(balance.get("balance"))
        if outgoing:
            available = held - _decimal(balance.get("selling_liabilities"))
        else:
            available = _decimal(balance.get("limit")) - held - _decimal(balance.get("buying_liabilities"))
        if available < needed:
            category="spendable balance" if outgoing else "receiving trustline capacity"
            raise WalletOperationError(
                f"Insufficient {value.code} {category}: {max(Decimal('0'),available):f} available; "
                f"{needed:f} required. Reduce quantity or update the exact trustline.")


def prepare_limit(network, account, side, base, quote, quantity, limit_price, *, getter=None):
    """Base quantity and quote per base for both limit sides."""
    if side not in ("buy", "sell"):
        raise WalletOperationError("Choose buy or sell.")
    getter = requests.get if getter is None else getter
    base_asset, quote_asset = _pair(account, base, quote)
    size, price = amount(quantity), order_price(limit_price)
    notional = _ceil_product(size, price)
    selling, buying = (quote_asset, base_asset) if side == "buy" else (base_asset, quote_asset)
    spend, receive = (notional, size) if side == "buy" else (size, notional)
    row, reserve, fee = _context(network, account, getter)
    _funding(row, reserve, fee, selling, buying, spend, receive, True)
    builder, expires = _builder(network, account, row, fee)
    operation = builder.append_manage_buy_offer_op if side == "buy" else builder.append_manage_sell_offer_op
    operation(selling, buying, str(size), price, offer_id=0)
    return _finish(builder, network, account, expires,
        f"Limit {side.upper()} · {base_asset.code}/{quote_asset.code}\n"
        f"Base: {asset_text(base_asset)}\nQuote: {asset_text(quote_asset)}\n"
        f"Base quantity: {size}\nLimit quote per base: {price.n}/{price.d}\n"
        f"Limit notional (rounded up): {notional} {quote_asset.code}\n"
        f"Potential additional reserve: {reserve} XLM\nMaximum network fee: {Decimal(fee)/10_000_000} XLM\n"
        "May fill immediately, partially, or leave an open offer. Ledger confirmation is not proof of fill. "
        "An outstanding offer does not expire when the transaction expires.")



def verify_limit_intent(prepared, side, base, quote, quantity, limit_price):
    """Independently bind a direct placement to the exact clicked ticket."""
    try:
        if side not in ("buy","sell"):
            raise ValueError
        base_asset,quote_asset=_pair(prepared.account,base,quote)
        size,price=amount(quantity),order_price(limit_price)
        envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[prepared.network])
        tx=envelope.transaction
        bounds=tx.preconditions.time_bounds
        op,=tx.operations
        selling,buying=(quote_asset,base_asset) if side=="buy" else (base_asset,quote_asset)
        expected=ManageBuyOffer if side=="buy" else ManageSellOffer
        if (type(op) is not expected or op.source is not None or op.offer_id!=0
                or op.selling!=selling or op.buying!=buying or Decimal(op.amount)!=size
                or (op.price.n,op.price.d)!=(price.n,price.d)
                or tx.source.account_id!=prepared.account or tx.source.account_muxed_id is not None
                or not 100<=tx.fee<=100_000 or bounds is None or bounds.min_time!=0
                or bounds.max_time!=prepared.expires or not int(time())<prepared.expires<=int(time())+TIMEOUT
                or envelope.hash_hex()!=prepared.tx_hash or envelope.signatures):
            raise ValueError
    except Exception:
        raise WalletOperationError("Prepared order does not match the clicked ticket. No order placed.") from None


def prepare_amend(network, account, selected, quantity, limit_price, *, getter=None):
    """Amend in canonical selling units and buying-per-selling price."""
    getter = requests.get if getter is None else getter
    size, price = amount(quantity), order_price(limit_price)
    row, reserve, fee = _context(network, account, getter)
    offer = _fresh_offer(network, account, selected, getter)
    selling, buying = _pair(account, offer.selling, offer.buying)
    receive = _ceil_product(size, price)
    _funding(row, reserve, fee, selling, buying, size, receive, False)
    builder, expires = _builder(network, account, row, fee)
    builder.append_manage_sell_offer_op(selling, buying, str(size), price, offer_id=offer.offer_id)
    return _finish(builder, network, account, expires,
        f"Amend offer #{offer.offer_id}\nSelling: {offer.selling}\nBuying: {offer.buying}\n"
        f"Observed previous selling amount: {offer.amount}\nNew selling amount: {size}\n"
        f"New buying units per selling unit: {price.n}/{price.d}\n"
        f"Maximum network fee: {Decimal(fee)/10_000_000} XLM\n"
        "Available funds are checked without crediting old liabilities. The offer can fill or change before submission; "
        "review its status before signing. This sets the remaining offer, not the original order's total.")


def prepare_cancel(network, account, selected, *, getter=None):
    getter = requests.get if getter is None else getter
    row, reserve, fee = _context(network, account, getter)
    offer = _fresh_offer(network, account, selected, getter)
    selling, buying = parse_asset(offer.selling), parse_asset(offer.buying)
    if _native_available(row, reserve, 0, fee) < 0:
        raise WalletOperationError("Insufficient available XLM for the cancellation fee.")
    builder, expires = _builder(network, account, row, fee)
    builder.append_manage_sell_offer_op(selling, buying, "0", Price(offer.n, offer.d), offer_id=offer.offer_id)
    return _finish(builder, network, account, expires,
        f"Cancel offer #{offer.offer_id}\nSelling: {offer.selling}\nBuying: {offer.buying}\n"
        f"Observed remaining selling amount: {offer.amount}\nMaximum network fee: {Decimal(fee)/10_000_000} XLM\n"
        "Cancels the remaining offer only. A fill before cancellation cannot be reversed.")


def verify_offer_change_intent(prepared,kind,selected,quantity=None,limit_price=None):
    """Bind an existing offer amendment or cancellation to the exact clicked terms."""
    try:
        if kind not in ("amend","cancel") or not isinstance(selected,Offer) or selected.seller!=prepared.account:
            raise ValueError
        selling,buying=parse_asset(selected.selling),parse_asset(selected.buying)
        size=amount(quantity) if kind=="amend" else Decimal("0")
        price=order_price(limit_price) if kind=="amend" else Price(selected.n,selected.d)
        env=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[prepared.network])
        tx=env.transaction
        bounds=tx.preconditions.time_bounds
        op,=tx.operations
        if (type(op) is not ManageSellOffer or op.source is not None or op.offer_id!=selected.offer_id
                or op.selling!=selling or op.buying!=buying or Decimal(op.amount)!=size
                or (op.price.n,op.price.d)!=(price.n,price.d)
                or tx.source.account_id!=prepared.account or tx.source.account_muxed_id is not None
                or not 100<=tx.fee<=100_000 or bounds is None or bounds.min_time!=0
                or bounds.max_time!=prepared.expires or not int(time())<prepared.expires<=int(time())+TIMEOUT
                or env.hash_hex()!=prepared.tx_hash or env.signatures):
            raise ValueError
    except Exception:
        raise WalletOperationError("Prepared offer change does not match the selected offer and terms.") from None
