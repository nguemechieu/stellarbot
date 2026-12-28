"""Explicit device-local OS credential storage, no generic or plaintext fallback."""
import sys
import importlib
from stellar_sdk import Keypair

from stellarbot_app.public_account import valid_account


class VaultError(RuntimeError):
    """Safe, user-actionable credential errors (never include backend exception text)."""


# Instantiate only OS-backed keyring classes, never a user-selected/fallback plugin.
_BACKENDS={
    "win32":("keyring.backends.Windows","WinVaultKeyring"),
    "darwin":("keyring.backends.macOS","Keyring"),
    "linux":("keyring.backends.SecretService","Keyring"),
}
_SUPPORTED=("testnet","mainnet")


class CredentialVault:
    """Store only the exact Stellar seed explicitly chosen by the local user."""

    @staticmethod
    def _backend():
        spec=_BACKENDS.get(sys.platform)
        if spec is None:
            raise VaultError("No supported operating-system credential vault.")
        try:
            module,name=spec
            cls=getattr(importlib.import_module(module),name)
            backend=cls()
            if type(backend).__module__!=module or type(backend).__name__!=name or backend.priority<=0:
                raise ValueError
            return backend
        except Exception:
            raise VaultError("The operating-system credential vault is unavailable. No secret was saved.") from None

    @classmethod
    def available(cls):
        try:
            cls._backend()
            return True
        except VaultError:
            return False

    @staticmethod
    def _identity(network,account):
        if network not in _SUPPORTED or not valid_account(account):
            raise VaultError("Choose a valid public account and network.")
        return "StellarBot/Wallet/"+network,account

    @staticmethod
    def _check(account,secret):
        try:
            if not isinstance(secret,str) or Keypair.from_secret(secret).public_key!=account:
                raise ValueError
        except Exception:
            raise VaultError("The saved or supplied key does not match this wallet.") from None

    @classmethod
    def save(cls,network,account,secret):
        service,user=cls._identity(network,account)
        cls._check(account,secret)
        backend=cls._backend()
        try:
            backend.set_password(service,user,secret)
        except Exception:
            raise VaultError("Could not save the secret to the OS credential vault.") from None

    @classmethod
    def load(cls,network,account):
        service,user=cls._identity(network,account)
        backend=cls._backend()
        try:
            secret=backend.get_password(service,user)
        except Exception:
            raise VaultError("Could not unlock the OS credential vault.") from None
        if not secret:
            raise VaultError("No saved secret for this wallet and network.")
        cls._check(account,secret)
        return secret

    @classmethod
    def forget(cls,network,account):
        service,user=cls._identity(network,account)
        backend=cls._backend()
        try:
            backend.delete_password(service,user)
        except Exception:
            raise VaultError("Could not remove the saved secret, or none is stored for this wallet.") from None
