"""Bounded, read-only Stellar Horizon account observations."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import requests
from stellar_sdk import StrKey

HORIZON = {
    "mainnet": "https://horizon.stellar.org",
    "testnet": "https://horizon-testnet.stellar.org",
}


class ObservationError(ValueError):
    """Safe error for display; never includes request or response body."""


def valid_account(account_id: str) -> bool:
    return isinstance(account_id, str) and StrKey.is_valid_ed25519_public_key(account_id)


@dataclass(frozen=True)
class Balance:
    code: str
    issuer: str
    amount: Decimal
    authorized: bool | None
    kind: str
    limit: Decimal | None = None
    buying_liabilities: Decimal | None = None
    selling_liabilities: Decimal | None = None


@dataclass(frozen=True)
class AccountSnapshot:
    account_id: str
    network: str
    ledger: int
    observed_at: datetime
    balances: tuple[Balance, ...]


def _parse_balance(row: dict) -> Balance:
    if not isinstance(row, dict):
        raise ObservationError("Invalid balance record.")
    kind = row.get("asset_type")
    raw = row.get("balance")
    try:
        if not isinstance(raw, str) or len(raw) > 32:
            raise ValueError
        amount = Decimal(raw)
        if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -7:
            raise ValueError
    except (InvalidOperation, ValueError):
        raise ObservationError("Invalid balance amount.") from None
    def optional_amount(name):
        value = row.get(name)
        if value is None:
            return None
        try:
            if not isinstance(value, str) or len(value) > 32:
                raise ValueError
            number = Decimal(value)
            if not number.is_finite() or number < 0 or number.as_tuple().exponent < -7:
                raise ValueError
            return number
        except (InvalidOperation, ValueError):
            raise ObservationError("Invalid balance liability or limit.") from None

    liabilities = (optional_amount("buying_liabilities"), optional_amount("selling_liabilities"))
    if kind == "native":
        return Balance("XLM", "", amount, None, kind, None, *liabilities)
    if kind == "liquidity_pool_shares":
        pool = row.get("liquidity_pool_id")
        if not isinstance(pool, str) or len(pool) != 64 or any(
            c not in "0123456789abcdef" for c in pool
        ):
            raise ObservationError("Invalid liquidity pool identity.")
        return Balance("Pool share", pool, amount, None, kind)
    if kind not in {"credit_alphanum4", "credit_alphanum12"}:
        raise ObservationError("Unsupported balance type.")
    code, issuer = row.get("asset_code"), row.get("asset_issuer")
    upper = 4 if kind == "credit_alphanum4" else 12
    if (not isinstance(code, str) or not 1 <= len(code) <= upper
            or not code.isascii() or not code.isalnum()
            or not valid_account(issuer)):
        raise ObservationError("Invalid issued asset identity.")
    authorized = row.get("is_authorized")
    if not isinstance(authorized, bool):
        authorized = None
    return Balance(code, issuer, amount, authorized, kind, optional_amount("limit"), *liabilities)


def fetch_account(account_id: str, network: str, *, get=None) -> AccountSnapshot:
    """Only GET a fixed Horizon host. Reject incomplete or mismatched observations."""
    if not valid_account(account_id):
        raise ObservationError("Enter a valid Stellar public account address.")
    if network not in HORIZON:
        raise ObservationError("Unsupported Stellar network.")
    get = get or requests.get
    try:
        response = get(f"{HORIZON[network]}/accounts/{account_id}",
                       timeout=(3, 8), allow_redirects=False)
        if response.status_code == 404:
            raise ObservationError("Account not activated on the selected network.")
        if response.status_code != 200:
            raise ObservationError("Horizon account data is unavailable.")
        body = response.json()
    except ObservationError:
        raise
    except (requests.RequestException, ValueError):
        raise ObservationError("Horizon account data is unavailable.") from None
    if not isinstance(body, dict) or body.get("account_id") != account_id:
        raise ObservationError("Account identity did not match the request.")
    ledger = body.get("last_modified_ledger")
    rows = body.get("balances")
    if type(ledger) is not int or ledger < 1 or not isinstance(rows, list) or not rows:
        raise ObservationError("Incomplete Horizon account evidence.")
    balances = tuple(_parse_balance(row) for row in rows)
    identities = {(row.kind, row.code, row.issuer) for row in balances}
    if len(identities) != len(balances) or sum(b.kind == "native" for b in balances) != 1:
        raise ObservationError("Ambiguous balance evidence.")
    return AccountSnapshot(account_id, network, ledger, datetime.now(timezone.utc), balances)

