"""Read-only, account-qualified execution observations for reviewed Stellar transactions."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import re
from time import time

import requests

from stellarbot_app.public_account import valid_account
from stellarbot_app.wallet_operations import (
    PASSPHRASES, WalletOperationError, _get, _integer, _response, reconcile,
)

TERMINAL = frozenset({"CONFIRMED", "FAILED_ON_LEDGER", "EXPIRED_NOT_FOUND"})
STATES = TERMINAL | {"AWAITING_LEDGER", "UNCONFIRMED", "UNAVAILABLE"}


@dataclass(frozen=True)
class ExecutionEvidence:
    network: str
    account: str
    tx_hash: str
    expires: int
    state: str
    observed_at: str
    ledger: int | None = None
    ledger_time: str | None = None
    operation_count: int | None = None
    fee_stroops: int | None = None
    detail: str = ""

    @property
    def terminal(self):
        return self.state in TERMINAL

    def public_record(self):
        return asdict(self)


def validate_identity(network, account, tx_hash, expires):
    if (network not in PASSPHRASES or not valid_account(account)
            or not isinstance(tx_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", tx_hash)
            or type(expires) is not int or not 0 < expires < 253402300800):
        raise WalletOperationError("Invalid reviewed transaction identity.")


def _optional_integer(value, *, maximum):
    if value is None:
        return None
    parsed = _integer(value)
    if parsed > maximum:
        raise WalletOperationError("Invalid transaction evidence.")
    return parsed


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise WalletOperationError("Invalid transaction timestamp.")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise WalletOperationError("Invalid transaction timestamp.") from None


def restore_evidence(value, key):
    """Strictly restore only the public evidence fields, never a signed envelope."""
    if not isinstance(value, dict) or set(value) != set(ExecutionEvidence.__dataclass_fields__):
        raise WalletOperationError("Execution history entry invalid.")
    result = ExecutionEvidence(**value)
    validate_identity(result.network, result.account, result.tx_hash, result.expires)
    if ((result.network, result.account) != key or result.state not in STATES
            or not isinstance(result.detail, str) or len(result.detail) > 300):
        raise WalletOperationError("Execution history scope or state invalid.")
    _timestamp(result.observed_at)
    if result.ledger is not None and (type(result.ledger) is not int or result.ledger <= 0):
        raise WalletOperationError("Invalid execution ledger.")
    if result.ledger_time is not None:
        _timestamp(result.ledger_time)
    for v in (result.operation_count, result.fee_stroops):
        if v is not None and (type(v) is not int or v < 0):
            raise WalletOperationError("Invalid execution measurement.")
    if result.state in {"CONFIRMED", "FAILED_ON_LEDGER"} and (result.ledger is None or result.ledger_time is None):
        raise WalletOperationError("Terminal transaction lacks ledger evidence.")
    return result


def observe_execution(network, account, tx_hash, expires, *, getter=None, now=None):
    """Observe the EXACT reviewed hash and account. Never submit, sign or retry.

    A successful ledger transaction is not proof that an offer filled or that
    its intended financial result occurred. 404 before expiry is not failure.
    Existing wallet reconciliation verifies expiry against retained history.
    """
    validate_identity(network, account, tx_hash, expires)
    getter = requests.get if getter is None else getter
    now = int(time()) if now is None else now
    observed_at = datetime.fromtimestamp(now, timezone.utc).isoformat()

    def result(state, detail, **fields):
        return ExecutionEvidence(network, account, tx_hash, expires, state, observed_at,
                                 detail=detail, **fields)
    try:
        if _get(network, "/", getter).get("network_passphrase") != PASSPHRASES[network]:
            return result("UNCONFIRMED", "Provider network identity did not match.")
        status, record = _response("GET", network, "/transactions/" + tx_hash, getter=getter)
        if status == 404:
            if now <= expires:
                return result("AWAITING_LEDGER", "Hash not found; the reviewed envelope may still be valid.")
            # Use the existing time-bound, ledger-retention-aware reconciliation.
            if reconcile(network, tx_hash, expires=expires, getter=getter) == "EXPIRED_NOT_FOUND":
                return result("EXPIRED_NOT_FOUND", "Expiry and retained ledger coverage verified; exact hash not found.")
            return result("UNCONFIRMED", "Expired by local clock, but ledger absence is not proven.")
        if status != 200:
            return result("UNAVAILABLE", "Horizon transaction observation unavailable.")
        if (record.get("hash") != tx_hash or record.get("source_account") != account
                or type(record.get("successful")) is not bool):
            return result("UNCONFIRMED", "Transaction, source account or result identity did not match.")
        ledger = _integer(record.get("ledger"))
        stamp = _timestamp(record.get("created_at"))
        if ledger <= 0 or stamp.timestamp() > min(now + 5, expires):
            return result("UNCONFIRMED", "Ledger sequence or reviewed time bounds did not match.")
        count = _optional_integer(record.get("operation_count"), maximum=100)
        fee = _optional_integer(record.get("fee_charged"), maximum=2**63-1)
        if count == 0:
            return result("UNCONFIRMED", "Transaction operation count invalid.")
        fields = dict(ledger=ledger, ledger_time=stamp.isoformat(),
                      operation_count=count, fee_stroops=fee)
        if record["successful"]:
            return result("CONFIRMED", "Transaction applied on ledger. Offer fills and settlement require separate evidence.", **fields)
        return result("FAILED_ON_LEDGER", "Transaction recorded as unsuccessful on ledger; inspect account activity separately.", **fields)
    except (WalletOperationError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return result("UNAVAILABLE", "Provider evidence unavailable or invalid; no retry or unlock inferred.")
