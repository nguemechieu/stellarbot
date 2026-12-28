# StellarBot architecture and release boundaries

## Supported application

The installed `stellarbot` command launches the original `src.modules.frames.legacy_app.StellarBot` controller. Login verifies the public account on the selected network asynchronously; the original Home, Dashboard and 16 tabs load from their existing modules, and File → Log out clears account context. Public login is read-only. Optional key matching is local; without explicit opt-in it is discarded. The opt-in signing session holds a matching keypair only in process memory for at most 15 minutes. The monitor remains available through `stellarbot --monitor`. Other supported paths:

- **Desktop monitor:** `stellarbot_app.watch_account` uses PySide6 and the public-account service. Only a public Stellar account address is accepted. Testnet is the default; Mainnet public observation is read-only. Requests are bounded and redirects refused; account and network changes invalidate older results. Balance data uses Decimal and exact issuer/pool identifiers. The branding upgrade in PR #5 adds the orbital market-signal logo, responsive account-scope cards, visible observation metadata, keyboard focus indicators, and an explicit read-only safety banner; changes remain separate until independently reviewed. Observations are not settlement or spendability evidence.
- **Paper research:** `stellarbot research` loads explicit local JSON, validates completed contiguous candles, then runs the deterministic offline strategy and funded-only model in `stellarbot_app.research`. It returns JSON evidence, with no network dependency, signing capability, or provider order execution. The desktop Paper Research workspace delegates to the same engine in a bounded cancellable worker, clears superseded evidence, renders a read-only equity/drawdown preview and allows explicit non-overwriting JSON export. See [RESEARCH.md](RESEARCH.md).

The release package includes the original frame and engine modules so the original workstation is preserved; unused `src/bot` and `src/modules/classes` remain outside the distribution. Legacy frame paint and data paths still need deeper functional verification. Example metrics are labeled as such; public monitoring and research do not submit orders. Wallet-authorized operations are isolated from the research engine and use a separate bounded signer. The prior engine's unbounded loops, raw signing, plaintext credentials and unsafe pickle loading are not permitted in the candidate. The public account monitor never accepts keys. The credential rotation and incident checklist is in [SECURITY.md](../SECURITY.md).

- **Market data:** `stellarbot market-data` uses a bounded read-only Horizon adapter with fixed network roots, exact assets, ledger bounds, aligned half-open pages, continuity validation and response/dataset hashes. It publishes a compatible local dataset only when all expected buckets are present; no credentials or wallet access. See [MARKET_DATA.md](MARKET_DATA.md).

## Development workflow

1. Work on a feature branch based on `dev`.
2. Install a clean Python environment, upgrade pip and setuptools to a patched release (`python -m pip install --upgrade pip 'setuptools>=84.1,<90'`), then run `python -m pip install '.[test]'`. The Python 3.11 GitHub runners carry older setuptools with known vulnerabilities; isolated wheel builds do not upgrade that preinstalled package.
3. Run `python -m pytest --cov=stellarbot_app --cov-report=term-missing --cov-fail-under=80`. Coverage is explicitly the supported package, not the archived legacy desktop.
4. Run `python -m pip check`, `python -m pip_audit`, `python -m build`, `python -m twine check dist/*`, and `python test/check_wheel.py`. Last command installs the wheel outside the repository and verifies desktop startup. Set `QT_QPA_PLATFORM=offscreen` for headless smoke.
5. Review CI Linux/Windows matrix and Docker smoke on the exact feature commit. Real device UI and real public network reads are separate evidence; fake fixtures are synthetic.
6. Promote only reviewed, passing changes from dev into master with owner approval. The manual workflow stages downloadable artifacts; it never uploads to a package registry by itself.

See [release readiness](RELEASE_READINESS.md) for the remaining trading gates.



## Modern workspace data flow

The existing SmartBot owns a session-scoped WorkspaceRecords cache. One bounded refresh worker reads the selected account and recent Horizon transactions, effects, offers, payments, trades, ledgers, market catalog and account liquidity-pool positions. Each endpoint has independent availability and timestamps. A failed read preserves previously observed records as stale, not zero. Original record frames share a sortable/filterable RecordPanel with explicit record identity for Details and Copy; duplicated Ledger headings route users to the original Activity frames. DEX chart and order-book reads use a single outstanding latest-generation worker per source, and chart variants share the exact same accepted candle observations. Research risk controls use the existing ResearchConfig validator and paper report, never a live risk engine. Logout closes the public session, stops research and safely cancels retired work. Logout also revokes the separate local signer and stops new automated execution. Existing ledger submissions may still require reconciliation; a resting manual limit offer may continue to fill.

## Execution and trust boundaries

| Component | Responsibility | Boundary |
| --- | --- | --- |
| `stellarbot_app.public_account`, `workspace_records` | Observe public account, balances, history and ledger state | No signing keys; stale and unavailable data are not spendable funds |
| `stellarbot_app.market_data`, `market_intelligence`, `research` | Exact-asset market evidence, complete candles and paper simulations | No pending financial operations or live authorizations |
| `stellarbot_app.dex_orders`, `wallet_operations` | Construct bounded Classic offer or wallet instructions | Exact network, issuer, sequence, liabilities, reserves, trustlines, fee and expiry checks |
| `src.modules.engine.session_signing` | Local, opt-in scoped signing | Verify operation allowlist, source, network, transaction identity and time bounds; revoke at logout, lock, account/network change or expiry |
| `src.modules.engine.bot_execution` | Optional funded Classic conversion within an authorized mandate | One exact market, fixed asset quantity, price/spread bounds, attempts and duration; no raw key handed to bot |
| `stellarbot_app.execution_monitor` and the shared pending journal | Independently observe ledger result and preserve unresolved identity | No blind retry; write terminal evidence before releasing pending hash |

Default public login and paper research never sign. Manual limit offer placement follows the installed version's [DEX order guide](DEX_ORDERS.md); the RC3 candidate removes raw envelope interaction and second confirmation for direct local Buy/Sell, while other wallet workflows retain explicit review. Manual offers can remain open after expiry, unlike the bot's immediate bounded conversions. Mainnet submission and automation have separate disabled-by-default launch controls. See [Security](../SECURITY.md), [Bot execution](BOT_EXECUTION.md) and the [release checklist](RELEASE_READINESS.md).

## Documentation

Use the [documentation home](wiki/Home.md) for installation, operations, troubleshooting and release distribution. Keep canonical details in the repository under review; the published GitHub wiki can link to this approved versioned material.
