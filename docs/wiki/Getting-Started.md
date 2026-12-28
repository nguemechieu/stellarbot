# Getting started

[Documentation home](Home.md)

## Supported installation

- Python 3.11–3.13, Windows and Linux CI; macOS physical compatibility is not verified.
- Download only an owner-approved, versioned artifact with a matching SHA-256 checksum. The planned official distribution is TradeAdviser.org; until an approved package appears there, use the repository's [release status](../RELEASE_READINESS.md) and exact GitHub CI evidence. A CI artifact is a release candidate, not a public stable release.
- A wheel or source distribution requires Python; it is not a standalone Windows installer. The current package pins its PySide6 dependency; do not mix independent Qt versions.

On Linux, missing Qt system libraries may be resolved with the distribution's standard packages; the requirements and source installation commands are in the [README](../../README.md#getting-started).

### Verify and install a released wheel

Check the expected SHA-256 against the independently retrieved release manifest before installing. Use PowerShell `Get-FileHash -Algorithm SHA256 -LiteralPath <filename>` or Linux `sha256sum <filename>`. If the digest differs, stop: do not run the file.

In a new directory, using the supported Python interpreter:

```bash
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on Linux. Replace the placeholder below with the verified local wheel path.

```bash
python -m pip install 'setuptools>=84.1,<90'
python -m pip install "<verified-wheel-filename>"
stellarbot --version
stellarbot --smoke-test
stellarbot
```

The smoke test opens and closes the GUI without contacting the network. `stellarbot --monitor` opens the standalone read-only account monitor.

## First session

1. Select **Testnet** for development testing. Mainnet is not a test environment.
2. Enter the public Stellar account address and authenticate the chosen network. Public account login does not require a secret.
3. Open Dashboard or the DEX workspace. The wallet balances, recent offers and history are observations, not guaranteed spendable amounts.
4. Choose the exact asset/issuer; a symbol by itself is insufficient. Selecting a book price or chart is not permission to trade.
5. Use **File → Log out** before changing accounts or networks. For the optional local signer, **Lock signing** revokes authority immediately.

Do not reuse exposed or historically committed keys. See [Trading and signing](Trading-and-Signing.md) before enabling any signing.
