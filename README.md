# StellarBot

StellarBot is a Python desktop project for Stellar account monitoring and trading research. This **1.1.0rc1 development candidate** is intentionally read-only while the old execution paths are audited. No live trading, payment, trustline change, wallet generation or automated signing is available. Offline paper research produces clearly labeled hypothetical fills only.

## Run the reviewed account monitor

Use Python 3.11–3.13 (CI validates the listed matrix; see Actions for actual results).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
python -m pip install --upgrade pip "setuptools>=84.1,<90"
python -m pip install .
stellarbot
```

Choose **Testnet** (default) or **Mainnet** (public read-only), enter a valid public Stellar address (G...), then check balances. The monitor shows the issuer or liquidity-pool identity, observed balance, trustline authorization when present, timestamp and last account modification ledger. Observed balances are not proof of spendable funds. No wallet secret is needed. Changing account/network discards previous evidence.

```bash
stellarbot --version
stellarbot --smoke-test
python -m pip install '.[test]'
python -m pytest
python -m build
```

The smoke test opens and closes the GUI without internet or financial operations. Linux requires the Qt system libraries; CI uses an offscreen backend. The previous `src/` modules remain in the repository for incremental remediation, but are not shipped as supported entrypoints or advertised features. Legacy signing, plaintext export and untrusted pickle loading paths are disabled. Do not run an old executable, import a bundled database, or reuse exposed secrets. See [SECURITY.md](SECURITY.md).

## Offline paper research

Select **Open Paper Research** on the desktop to load a local dataset, set the cutoff and risk parameters, run/cancel the experiment, review equity and drawdown, and export the full report. You can also run `stellarbot research --help` to evaluate a local issuer-qualified candle dataset with funded-only, next-candle-open simulated execution. The [research guide](docs/RESEARCH.md) describes the dataset schema, exact accounting and risk controls, and the [architecture guide](docs/ARCHITECTURE.md) documents the supported entrypoints and validation pipeline.

## Historical market data

Use `stellarbot market-data --help` to import an exact Stellar asset pair from Horizon, with public network and retained-ledger validation, complete candle coverage, and a dataset hash/coverage receipt. Incomplete or unsupported windows produce a blocked receipt and no dataset. Open the generated JSON in Paper Research. See [market data guide](docs/MARKET_DATA.md).

## Release gate

CI must pass regression tests, dependency audit, packaging checks, and clean-wheel GUI startup. A future trading release additionally requires issuer-qualified instrument selection, completed candles, funded-spot constraints, explicit time-scoped signing, reconciliation and failure recovery, real isolated Testnet evidence and an independent security review. No public release or upload is performed automatically by this draft.

The authoritative repository [LICENSE](LICENSE) is Apache-2.0. The earlier README and metadata disagreed; this candidate follows the checked-in license file.

[Source and issues](https://github.com/nguemechieu/stellarbot)
