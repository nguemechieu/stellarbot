"""Opt-in OS-vault acceptance check. Never use an existing wallet or any network."""

import argparse

from stellar_sdk import Keypair

from src.modules.engine.credential_vault import CredentialVault, VaultError


def check_device_vault(vault=CredentialVault):
    """Return status and safe evidence using a fresh, never-funded Testnet key."""
    if not vault.available():
        return 2, "No supported OS credential vault is available; no secret was written."
    key = Keypair.random()
    account = key.public_key
    secret = key.secret
    success = False
    clean = False
    try:
        vault.save("testnet", account, secret)
        success = vault.load("testnet", account) == secret
    except VaultError:
        pass
    finally:
        try:
            vault.forget("testnet", account)
        except VaultError:
            pass
        try:
            vault.load("testnet", account)
        except VaultError as error:
            clean = str(error) == "No saved secret for this wallet and network."
        del secret, key
    if not clean:
        return 1, (
            "Could not verify deletion of the disposable credential. "
            f"Remove StellarBot/Wallet/testnet for public test account {account} "
            "from the OS credential vault. No funds or network were involved."
        )
    if not success:
        return 1, "Device vault round trip failed; disposable entry removed."
    return 0, "PASS: secure vault save, retrieval and verified deletion. No network or funds used."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true",
        help="Explicitly allow creation and deletion of a fresh disposable Testnet credential.",
    )
    args = parser.parse_args(argv)
    if not args.check:
        parser.print_help()
        return 2
    code, message = check_device_vault()
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
