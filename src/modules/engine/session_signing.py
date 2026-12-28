"""Explicit, short-lived local signing authority, isolated from SmartBot and storage."""
from os import environ
from time import monotonic, time
from threading import RLock

import requests
from stellar_sdk import Keypair, TransactionEnvelope

from stellarbot_app.wallet_operations import (
    PASSPHRASES, WalletOperationError, _context, validate_signed, _submit_verified_signed,
)

SESSION_SECONDS = 15 * 60
_ALLOWED = {
    "buy": (("ManageBuyOffer",),),
    "sell": (("ManageSellOffer",),),
    "amend": (("ManageSellOffer",),),
    "cancel": (("ManageSellOffer",),),
    "trust": (("ChangeTrust",),),
    "remove": (("ChangeTrust",),),
    "remove_pool": (("ChangeTrust",),),
    "pool": (("LiquidityPoolDeposit",), ("ChangeTrust", "LiquidityPoolDeposit")),
    "withdraw": (("LiquidityPoolWithdraw",),),
}


class SessionSigner:
    """Keeps a keypair only in process RAM; no claim of secure memory erasure."""

    def __init__(self, keypair, network, account, *, clock=monotonic, mainnet_manual=False):
        if network not in PASSPHRASES or keypair.public_key != account or not keypair.can_sign():
            raise WalletOperationError("Signing credential does not match the selected account.")
        self.network, self.account = network, account
        self._keypair = keypair
        self._mainnet_manual = network == "mainnet" and mainnet_manual is True
        self._clock = clock
        self._deadline = clock() + SESSION_SECONDS
        self._lock = RLock()

    def revoke(self):
        with self._lock:
            self._keypair = None

    def remaining(self):
        with self._lock:
            if self._keypair is None:
                return 0
            remaining = max(0, int(self._deadline - self._clock()))
            if not remaining:
                self._keypair = None
            return remaining

    def permits(self, network, account):
        return (network, account) == (self.network,self.account) and self.remaining() > 0

    def permits_manual_order(self, network, account):
        """Session-only consent applies to exact manual trades, never bots or other operations."""
        return self.permits(network,account) and (
            network != "mainnet" or self._mainnet_manual
            or environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS") == "1")

    def remember_secret_on_device(self):
        """Explicit post-login opt-in only; never expose a seed to the UI or settings."""
        from src.modules.engine.credential_vault import CredentialVault, VaultError
        with self._lock:
            if not self.permits(self.network,self.account):
                raise VaultError("Signing session expired before the vault could save the secret.")
            CredentialVault.save(self.network,self.account,self._keypair.secret)

    def authorize_manual_orders(self, network, account):
        """Grant only manual order consent for this existing, unexpired key session.

        Call after explicit approval in the connected workspace. This does not
        renew the deadline, broaden asset/operation permissions or enable a bot.
        """
        with self._lock:
            if not self.permits(network,account):
                raise WalletOperationError("Signing session expired or wallet changed. Enable trading again.")
            if network=="mainnet":
                self._mainnet_manual=True
            return self.permits_manual_order(network,account)

    def _require_manual(self, prepared):
        if not self.permits(prepared.network,prepared.account):
            raise WalletOperationError("Local signing session expired or changed. Enable trading again.")
        if not self.permits_manual_order(prepared.network,prepared.account):
            raise WalletOperationError("Mainnet manual order placement requires explicit session opt-in.")

    def sign_limit(self, prepared, terms):
        from stellarbot_app.dex_orders import verify_limit_intent
        with self._lock:
            self._require_manual(prepared)
            verify_limit_intent(prepared,*terms)
            return self._sign_reviewed(prepared,terms[0])

    def sign_offer_change(self, prepared, terms):
        from stellarbot_app.dex_orders import verify_offer_change_intent
        with self._lock:
            self._require_manual(prepared)
            verify_offer_change_intent(prepared,*terms)
            return self._sign_reviewed(prepared,terms[0])

    def sign_reviewed(self, prepared, kind):
        """Other wallet operations keep their independent application-wide gate."""
        with self._lock:
            if not self.permits(prepared.network,prepared.account):
                raise WalletOperationError("Local signing session expired or changed. Enable trading again.")
            if prepared.network == "mainnet" and environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS") != "1":
                raise WalletOperationError("Mainnet submission requires explicit application opt-in.")
            return self._sign_reviewed(prepared,kind)

    def _sign_reviewed(self, prepared, kind):
        with self._lock:
            try:
                envelope = TransactionEnvelope.from_xdr(prepared.xdr, PASSPHRASES[prepared.network])
                tx=envelope.transaction
                bounds=tx.preconditions.time_bounds
                if (envelope.hash_hex()!=prepared.tx_hash or envelope.signatures
                        or tx.source.account_id!=self.account
                        or bounds is None or bounds.max_time!=prepared.expires
                        or not int(time()) < prepared.expires <= int(time())+600
                        or tuple(type(op).__name__ for op in tx.operations) not in _ALLOWED.get(kind,())
                        or any(op.source is not None for op in tx.operations)):
                    raise ValueError
                envelope.sign(self._keypair)
                return validate_signed(prepared,envelope.to_xdr())
            except Exception:
                raise WalletOperationError("The reviewed transaction cannot be signed safely.") from None

    def sign_market(self, prepared, intent):
        """Only an explicit, freshly reviewed manual market intent may sign."""
        from stellarbot_app.dex_market import verify_market_intent
        with self._lock:
            self._require_manual(prepared)
            verify_market_intent(prepared,intent)
            try:
                envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[prepared.network])
                envelope.sign(self._keypair)
                return validate_signed(prepared,envelope.to_xdr())
            except Exception:
                raise WalletOperationError("Market order could not be signed safely.") from None

    def submit_manual_order(self,prepared,signed,*,terms=None,intent=None,offer_change=None,current, getter=None,poster=None):
        """Submit only an exact user-clicked Classic order with active session consent.

        The caller reserves the journal before calling this entry point. Recheck
        provider sequence and signing authority, then the session immediately before
        the one and only POST. Generic wallet and automated bot gates are unchanged.
        """
        from stellarbot_app.dex_orders import verify_limit_intent, verify_offer_change_intent
        from stellarbot_app.dex_market import verify_market_intent
        if sum(value is not None for value in (terms,intent,offer_change))!=1:
            raise WalletOperationError("Exactly one reviewed manual order is required.")
        def validate_intent():
            if intent is not None:
                verify_market_intent(prepared,intent)
            elif offer_change is not None:
                verify_offer_change_intent(prepared,*offer_change)
            else:
                verify_limit_intent(prepared,*terms)
        def active():
            self._require_manual(prepared)
            if not current():
                raise WalletOperationError("Signing session or account changed. No submission made.")
        active()
        validate_intent()
        try:
            envelope=TransactionEnvelope.from_xdr(validate_signed(prepared,signed),PASSPHRASES[prepared.network])
            if len(envelope.signatures)!=1:
                raise ValueError
            Keypair.from_public_key(prepared.account).verify(envelope.hash(),envelope.signatures[0].signature)
        except Exception:
            raise WalletOperationError("The signed order does not match the active account.") from None
        verify_local_submission(prepared,getter=getter)
        active()
        def before_post():
            validate_intent()
            active()
        return _submit_verified_signed(prepared,signed,getter=getter,poster=poster,before_post=before_post)

    def sign_bot(self, prepared, intent):
        from src.modules.engine.bot_execution import verify_conversion
        with self._lock:
            if not self.permits(prepared.network,prepared.account):
                raise WalletOperationError("Bot local signing authority expired.")
            verify_conversion(prepared,intent)
            try:
                envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[prepared.network])
                envelope.sign(self._keypair)
                return validate_signed(prepared,envelope.to_xdr())
            except Exception:
                raise WalletOperationError("Bot transaction could not be signed.") from None


def verify_local_submission(prepared, *, getter=None):
    """Recheck current sequence and single-key authority with fresh network evidence."""
    row, _, _ = _context(prepared.network,prepared.account,getter or requests.get)
    try:
        envelope=TransactionEnvelope.from_xdr(prepared.xdr,PASSPHRASES[prepared.network])
        if int(row["sequence"])+1 != envelope.transaction.sequence:
            raise WalletOperationError("Account sequence changed. Reconcile this instruction before preparing another.")
        threshold=row["thresholds"]["med_threshold"]
        # All currently allowed Classic operations use the medium threshold.
        signers=[s for s in row["signers"] if s.get("key")==prepared.account and s.get("type")=="ed25519_public_key"]
        if (type(threshold) is not int or not 0<=threshold<=255 or len(signers)!=1
                or type(signers[0].get("weight")) is not int
                or not max(1,threshold)<=signers[0]["weight"]<=255):
            raise WalletOperationError("The account requires additional or different signing authority. Use your external wallet.")
    except WalletOperationError:
        raise
    except (KeyError,TypeError,ValueError,AttributeError):
        raise WalletOperationError("Current signing authority could not be verified.") from None
