<p align="center">
  <img src="docs/assets/stellarbot.svg" alt="StellarBot orbital market-signal logo" width="96" height="96">
</p>

# StellarBot

**A desktop trading workstation for the Stellar network.**

StellarBot brings public account monitoring, issuer-qualified market data and reproducible strategy research into one Python desktop application. Its goal is reliable, wallet-authorized live trading on Stellar, with explicit execution controls and verifiable on-chain settlement.

[Getting started](#getting-started) · [Current features](#current-features) · [Market data and research](#market-data-and-research) · [Live trading roadmap](#live-trading-roadmap) · [Security](SECURITY.md) · [CI](https://github.com/nguemechieu/stellarbot/actions)

> **Development release candidate — 1.1.0rc10.** The original Login, Home and trading workspace are the default desktop application. Account observations and research are read-only and paper-only. It does not create wallets. An optional bounded autonomous Classic conversion workflow is available for explicit Testnet testing; Mainnet bot execution requires two separate opt-ins and independent verification. Public-address-only sign-in remains read-only; sign-in with a matching secret clearly authorizes manual trading on the selected network. The active signer lives in process memory at most 15 minutes. Optional device-local secret storage requires explicit opt-in to the operating system credential vault; the app never saves it in its settings. Market/Limit Buy/Sell and selected offer amendments/cancellations run directly in the background on one explicit click, with no success/transaction-detail popup. Errors or uncertain ledger outcomes are shown inline; execution evidence remains in the Activity and Execution Monitor. Trustline and liquidity-pool actions retain their separate review and external-wallet workflows. An active signer is reused without key re-entry; only a watch-only, locked or expired wallet requires a local masked unlock. No logout or hidden environment setting is needed. Other Mainnet wallet operations and bots keep their separate application gates. Real Testnet lifecycle and independent security acceptance are still required. Do not run older exposed-key builds with real funds.

## Modern desktop workspace

The original Login, Home, Dashboard and all 16 frame classes now share a unified navy-and-teal workspace. Navigation is grouped into Account, Markets, Trading and Activity, while the existing SmartBot and chart/strategy workflows remain intact. Duplicate headings, synthetic performance tables and inactive file/menu placeholders were consolidated; no account or financial data is deleted.

Public record tables support exact asset IDs, refresh, filter, sort, copy and details. Background reads distinguish verified empty results, refresh, unavailable and stale observations. The five DEX chart types share completed candle evidence, and the risk screen applies validated paper-study settings to the existing research engine. The [DEX terminal](docs/DEX_WORKSTATION.md) follows the TradeAdviser trading desk: searchable issuer-qualified watchlist, completed charts, market depth, Market/Limit ticket, recent market trades and account activity dock. Its compact toolbars prioritize charts; panels and individual charts can be moved, resized, detached to independent windows and redocked without duplicate sessions. Payment review remains read-only; market data is not an executable quote.

## Current features

| Capability | Status |
| --- | --- |
| Original Login, Home, Dashboard and 16 workspace tabs | Modernized in place; grouped navigation, public account session or opt-in 15-minute local signer, Testnet default |
| Stellar Testnet and Mainnet account monitoring | Available through the original workspace or optional monitor |
| Asset balances and trustline inspection | Available; exact issuer and liquidity-pool identity, not just token symbol |
| Trustlines and liquidity pools | Discover pools, create/deposit, withdraw, inspect ownership, and remove unused trustlines; local-session or external-wallet XDR review, explicit signed submission and ledger reconciliation; [guide](docs/WALLET_OPERATIONS.md) |
| Liquidity portfolio analytics | Read-only deposit/withdrawal history, reconciled share basis, pool-rate P&L estimates and JSON evidence; [guide](docs/LIQUIDITY_ANALYTICS.md) |
| Historical market data | Available through the read-only Horizon importer |
| Strategy backtesting | Available; deterministic MACD/RSI funded-spot simulation |
| Original DEX chart frames | Restored; Qt-native candle, bar, line, Heikin-Ashi and Renko rendering, with no Pillow dependency |
| Desktop research workspace | Available; input validation, cancellable runs, equity and drawdown charts, fill history and JSON export |
| DEX market watchlist and cross-asset pairs | Read-only top-of-book, exact-market pinning, quote spread screen and manual market selection including issued/issued pairs; [guide](docs/MARKET_WATCHLIST.md) |
| Technical analysis and market structure | Completed-candle indicators, causal confirmed swings and recent observed trade flow; [guide](docs/market-intelligence.md) |
| Market alerts and selected-market streaming | Exact midpoint/spread crossings, bounded Horizon SSE when verified and explicit polling fallback; [guide](docs/MARKET_ALERTS_STREAMING.md) |
| Portfolio exposure and risk | Exact-asset marks, LP underlying estimates, concentration, pricing coverage and illustrative stress, without treating unavailable balances as zero; [guide](docs/PORTFOLIO_RISK.md) |
| Financial news | Existing provider-sourced headline workspace, with source links and explicit unavailable state |
| Manual DEX limit offers | One-click funded market/limit buy/sell with active local signing; no raw XDR UI. Market conversions are atomically price-bounded; limit prices are manual or copied from the book. Amend/cancel uses the same signed, scoped manual session. No separate transaction receipt popup; errors and uncertain results appear inline, with full evidence in the execution monitor. All actions reconcile ledger results. [Guide](docs/DEX_ORDERS.md) |
| Execution monitoring | Account/network-scoped pending ledger evidence, bounded read-only monitoring and persistent terminal history; [guide](docs/EXECUTION_MONITOR.md) |
| Automated Classic spot conversions | Opt-in, one issuer-qualified market, session-bounded MACD/RSI, direct strict-send/receive conversion, no per-order prompts or resting orders; Testnet acceptance pending and Mainnet separately gated |

### Verified evidence

- A read-only Mainnet XLM/USDC historical import covered 48 of 48 hourly candles from December 26 to December 28, 2026 UTC, with zero missing buckets and verified Horizon network/ledger bounds. See [market data evidence](docs/MARKET_DATA.md).
- Automated tests exercise the supported application on Windows and Linux across Python 3.11, 3.12 and 3.13, including an 80% minimum coverage gate, clean-wheel installation and GUI smoke tests. The wheel check verifies the pinned Qt components and opens all 16 original workspace frames using an offline fixture. See the current CI for verification of that change. See the [current CI results](https://github.com/nguemechieu/stellarbot/actions/workflows/python-app.yml) for the exact revision; passing tests are not on-chain trading evidence.

## Getting started

### Requirements

- Python 3.11–3.13 and Git (the package metadata, CI matrix, and Docker build use this supported range).
- Qt for Python is installed through the single pinned `PySide6==6.12.1` dependency, which brings matching Essentials, Addons and Shiboken packages. Do not add separate unpinned Qt packages.
- Windows or Linux (automated CI matrix); macOS is not independently validated.
- An internet connection for Horizon account observations and data acquisition. Offline research and the smoke test do not require live financial access.
- No private key, API credential or wallet seed is required for public-account login. The original masked key field permits optional local matching only; it is cleared immediately and never saved or sent to a provider.

On Ubuntu or Debian, install the Qt runtime libraries if needed:

```bash
sudo apt-get update
sudo apt-get install -y libegl1 libgl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libxkbcommon0
```

### Install from source

The following commands deliberately select the development branch. For a reviewed release, use a separately approved release artifact or the reviewed commit instead.

```bash
git clone --branch dev https://github.com/nguemechieu/stellarbot.git
cd stellarbot
python -m venv .venv
```

Activate the environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# Linux/macOS shell
source .venv/bin/activate
```

Install and launch:

```bash
python -m pip install --upgrade pip "setuptools>=84.1,<90"
python -m pip install .
stellarbot
```

Run `stellarbot --version` to check the installed version. The command `stellarbot --smoke-test` opens and closes the GUI without contacting the network.

### Log in to the original StellarBot workspace

1. Select **Testnet** or **Mainnet**.
2. Enter a public Stellar account address beginning with `G`.
3. Click **Login**. The application checks the selected network and then opens the original Home workspace, Dashboard, and existing tabs. The optional masked key field checks that a key matches the public address locally; it grants no transaction authority.
4. Use **File → Log out** before switching accounts or networks. Previous account state and the running research process are detached. Run `stellarbot --monitor` for the optional standalone monitor.

An observed balance is not a confirmed spendable balance. Native XLM reserve requirements, liabilities, fees and trustline rules must be checked separately before any future transaction.

## Market data and research

### 1. Acquire historical candles

Use the built-in Horizon importer to acquire completed, contiguous candles for a specific asset pair and save a coverage receipt.

Example using the verified Mainnet USDC issuer and historical observation window above (read-only):

```bash
stellarbot market-data --network mainnet --base XLM --quote USDC:GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN --interval 3600 --start 1798243200 --end 1798416000 --output candles.json --receipt coverage.json
```

The importer validates the network passphrase, exact asset identifiers, retained ledger coverage, completed intervals and data integrity. It refuses gaps, invalid records and existing output files. The receipt records the requested scope, provider observation hashes and dataset SHA-256. Use fresh filenames for each download. Historical retention or provider availability may affect future attempts; verify issuer identity and data-use rights independently. See the [market data guide](docs/MARKET_DATA.md).

### 2. Run a paper experiment

In the original desktop workspace, select **Tools → Paper Research** (or **Open Paper Research** in the optional monitor), open `candles.json`, set the UTC cutoff to the dataset's exclusive end, configure strategy costs and risk settings, and run the experiment. Review the equity and drawdown curves, hypothetical fills, positions and evidence hashes. Export the full results as JSON.

Or use the command line:

```bash
stellarbot research --dataset candles.json --as-of 1798416000 --initial-cash 100 --fee-bps 30 --slippage-bps 20 --max-exposure 0.25 --drawdown-limit 0.10 --volume-participation 0.01
```

Initial cash is denominated in the pair's quote asset. Fees and slippage are assumptions, not live provider quotes. The versioned strategy evaluates completed candles and simulates funded, long-only execution at the next candle's open. It limits exposure and modeled liquidity, preserves costs, and distinguishes no-trade outcomes from break-even trades. A paper result is not proof of a live order, settlement or future profit.

See the [research guide](docs/RESEARCH.md) for the dataset contract, strategy rules and report interpretation.

## Live trading roadmap

Reliable Mainnet trading is a release requirement, not an advertised capability of this development candidate. The execution pathway must be proven incrementally:

| Stage | Acceptance requirements |
| --- | --- |
| Order review | Exact network, issuer, pair, current executable price, quantity, slippage, fees and expiry |
| Funded-spot preflight | Verified wallet ownership, available balances and liabilities, XLM reserve, trustline authorization and minimum trade constraints |
| Wallet authorization | Explicit, time-limited and revocable customer authorization; no plaintext signing keys or persistent unapproved trading authority |
| Transaction execution | Exact signed transaction validation, duplicate submission prevention, bounded failures and unambiguous confirmation states |
| Reconciliation and recovery | Independently verified on-chain receipt, original transaction identity, position and balance reconciliation, safe restart recovery and no blind retries |
| Testnet acceptance | Real isolated end-to-end transaction evidence, negative-case regressions and manual desktop acceptance |
| Mainnet activation | Independent security review, applicable compliance/eligibility review, exact release CI and separate owner approval |
| Live automation | Strategies can only act within authorized, expiring mandates and verified funded-spot limits; invalid or expired authorizations stop new execution |

No guarantee of bug-free trading or returns is made. See the [release readiness checklist](docs/RELEASE_READINESS.md).

## Development and quality checks

Work on feature branches from `dev`; use pull requests and promote to `master` only after the reviewed release passes its checks.

```bash
python -m pip install ".[test]"
python -m pytest --cov=stellarbot_app --cov-report=term-missing --cov-fail-under=80
python -m pip check
python -m pip_audit
python -m build
python -m twine check dist/*
python test/check_wheel.py
```

Use `QT_QPA_PLATFORM=offscreen` when running GUI tests without a display. The existing coverage gate measures `stellarbot_app`; separate desktop integration regressions exercise the restored original Login, Dashboard and frames. Whole-workstation coverage has not yet been established. The [release candidate workflow](https://github.com/nguemechieu/stellarbot/actions/workflows/python-publish.yml) builds and verifies Windows and Linux downloadable candidates with commit-bound SHA-256 manifests, without publishing to a package registry.

## Documentation

| Guide | Purpose |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Application structure, supported entrypoints and contribution workflow |
| [Market data](docs/MARKET_DATA.md) | Historical candles, coverage validation and reproducible evidence |
| [Paper research](docs/RESEARCH.md) | Dataset format, strategy logic, risk and simulated accounting |
| [Release readiness](docs/RELEASE_READINESS.md) | Verified functionality, acceptance gates and remaining blockers |
| [Security](SECURITY.md) | Credential protection, historical exposure and incident response |

## Security and support

Never enter wallet seeds into chat, issues or source code. Do not reuse previously exposed keys. The old signing and submission paths remain blocked, and historical credentials must be treated as potentially compromised; see [SECURITY.md](SECURITY.md). Do not run an old executable or reuse exposed secrets.

Report ordinary bugs through [GitHub Issues](https://github.com/nguemechieu/stellarbot/issues). Include your installed version, operating system, reproduction steps and sanitized error messages. Report security vulnerabilities privately to the repository owner; do not post credentials or sensitive wallet data in public issues.

## License

[Apache License 2.0](LICENSE). StellarBot is an independent application; it is not an official Stellar Development Foundation product.




See [Autonomous bot execution](docs/BOT_EXECUTION.md) for authorization, risk limits, and acceptance criteria.

### Remember your workspace

StellarBot restores locally saved workspace, chart tabs and exact issuer-qualified market selections, chart indicators, layout, order side/type/slippage, watchlist filter and paper research settings for the same public wallet and network. Window size is device-wide. Preferences never include order amounts or limit prices, signing grants, or private keys. Use Preferences to reset the selected wallet’s workspace preferences without deleting activity history.

At trading sign-in, select **Remember secret in this device’s secure credential vault** if desired. On a later login, explicitly choose **Trade with saved secret** for that exact wallet and network. The supported stores are Windows Credential Manager, macOS Keychain and Linux Secret Service; an unavailable store disables this option, with no plaintext fallback. Use **Forget saved secret** to delete the credential; this does not end an already-active signer, so also lock or log out if needed. No auto-login, auto-trade, or persistent trading authorization is granted. Trust the security of your operating-system account and device.

### Soroban Studio (local development)

Open **Tools → Soroban Studio** in the desktop workspace, or run
`stellarbot --soroban-studio` without connecting a wallet. Select a trusted local
Stellar CLI and Rust Cargo installation and an empty project directory, then
choose **Create contract**. Edit the generated Rust source in your preferred
editor; use **Compile WASM** and **Run unit tests** to inspect real local command
results. Existing projects can be selected by their `Cargo.toml` directory.

Follow the official [Stellar CLI manual](https://developers.stellar.org/docs/tools/cli/stellar-cli)
and [smart contract development docs](https://developers.stellar.org/docs/build/smart-contracts/overview)
to install the appropriate Rust target and compatible SDK. This workspace is
unsigned, uses a temporary Stellar CLI configuration without wallet aliases,
and does not use your StellarBot login or wallet. It cannot deploy,
upload, invoke or sign transactions. Development and any separate future
deployment should start on Testnet. Cargo and native tooling execute with your
OS permissions; only select trusted tools and source. A successful local
command is not evidence of security review or on-chain deployment.


### SmartBot Strategy Studio

In **Strategies → Create / backtest / assign strategy**, build a named
MACD/RSI or SMA crossover revision, backtest exact issuer-qualified candles,
save it and assign the validated hourly strategy to SmartBot. Then explicitly
authorize the bot for the account, pair, time and risk limits you choose.
Paper research and live execution remain separate; no backtest is an automatic
order or a promise of a profitable result. See [bot execution](docs/BOT_EXECUTION.md).
