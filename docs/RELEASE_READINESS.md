# Release candidate 1.1.0rc10

| Feature | State |
|---|---|
| Original Login, Home and 16 frame navigation | Restored; synthetic public-session integration tests; physical user acceptance pending |
| Desktop public account monitoring | Automated local GUI and mocked Horizon observations; physical Windows/Linux and real network evidence pending |
| Network-scoped Stellar public addresses | Validated checksum; Testnet default; Mainnet observation unless explicitly authorized locally |
| Balances and trustline state | Issuer / pool-aware decimal validation; not spendability evidence |
| Original SmartBot controls | Research default; optional explicitly authorized, bounded direct Classic conversions; local synthetic lifecycle tests pass, actual Testnet settlement still unverified |
| Manual transfer, trustline, liquidity, limit offer operations | Trustline/liquidity/offer management review; direct locally authorized Market/Limit Buy/Sell with internal envelope preparation and durable reconciliation; transfer remains read-only; manual Mainnet trading sign-in is explicit and session-only; no successful transaction-detail popup; actual financial settlement acceptance pending |
| Wallet creation / signing / recovery | Optional 15-minute local signing with in-workspace unlock/consent, no reconnect; external wallet remains supported; wallet creation/recovery and independent security proof pending |
| Offline MACD/RSI research and funded-spot paper simulation | Implemented, deterministic synthetic regression tests; real dataset provenance, benchmark/walk-forward verification pending |
| Desktop paper research workspace | Implemented, actual GUI entrypoint tested offscreen; physical device and real dataset validation pending |
| Horizon historical import | Actual Mainnet network and ledger bounds, 48 hourly XLM/USDC candles with zero missing buckets verified; licensing and independent data integrity review still pending |
| Other existing indicators and research tools | Preserved legacy source; not shipped until individually validated |
| Packaging and deployment | Wheel and source distribution; CI Linux and Windows matrix, Docker offscreen smoke. No publish or deploy |
| Credentials | Optional exact-account/network OS credential vault, explicit saved-secret sign-in and deletion; mocked backend and GUI tests; physical OS vault verification pending. Potential historical exposure still requires rotation and history review |
| Workspace preferences | Local typed account/network settings and window geometry; restores presentation only, not order terms or signing privileges |
| Third-party news / Telegram | No default keys; legacy outbound actions disabled. Reauthorization and consent needed |

Release acceptance: confirm CI on the exact commit, clean dependency audit, installed-wheel smoke, physical desktop tests, then owner review. A future trading release additionally needs execution lifecycle, funds/reserve/trustline preflight, precise assets, user-authorized signing, durable idempotency, confirmed settlement and controlled Testnet rehearsal. Never lower gates or treat paper signals as orders. Do not publish this candidate without approval.


## Live trading acceptance target

The final application must be capable of reliable, wallet-authorized live Stellar trading; research and public observation are foundations, not a substitute. Release in verified stages: exact issuer-qualified asset selection and current funded balances/reserves/trustline eligibility; deterministic price-bounded order review and network/expiry binding; secure independent wallet signing and explicit session/mandate constraints; durable transaction identity and no automatic replay on uncertain submission; reconciliation against finalized Horizon records plus restart/recovery tests; controlled Testnet lifecycle then separately approved Mainnet activation. No secret credentials in logs, Git history, settings, QR codes or analytical messages. A successful simulation or public market-data read does not verify financial execution. No promise of zero bugs or profit is made.



## Workspace modernization

The existing Login, Home, Dashboard, sixteen original frames, Preferences, Help and About are modernized in place. Dummy trades/metrics, duplicate ledger placeholders, and duplicate child-chart add/remove controls have been retired. Account and public history views now consume session-scoped Horizon observations; public Mainnet check of the USDC issuer account on Dec 28 02:07 UTC returned 2 balances, 50 transactions, 50 effects, 1 offer, 50 payments, 50 trades, 25 ledgers and 100 market assets; the account had zero liquidity-pool shares. Pool valuation is a proportional reserve estimate, not executable proceeds or P/L. Financial controls distinguish review-only actions from explicit order placement. Actual Testnet execution, wallet creation/recovery and independent settlement acceptance remain release blockers.

An independent read-only Mainnet XLM/USDC probe also verified the exact order-book base and issued counter, 20 observed bid levels and 20 ask levels, and a complete 48-hour one-hour candle window. No wallet signing or financial submission was involved.


## Candidate build and production promotion

1. Review the dev-targeted pull request, wait for all Windows/Linux Python
   3.11–3.13 tests, both coverage gates, dependency audit, Docker smoke and
   clean installed-wheel acceptance. CodeQL must have no unresolved actionable
   High/Critical issue; documented false positives require trace review.
2. After reviewed promotion into master, run **Verify Windows and Linux
   release candidates (no publish)** on the exact candidate commit. It repeats
   tests, both coverage gates, dependency audit, wheel/sdist builds and clean
   installation. Its artifacts include a release manifest identifying source
   commit, version, build runtime/platform and SHA-256 of each distribution.
   CI artifacts likewise include the manifest. Do not publish a package from
   an unreviewed source or an artifact with a mismatched checksum.
3. Conduct physical device checks of login, actual order-book/trade history,
   balance freshness, keyboard access, and visible activity panes. The current
   automated GUI smoke tests are offscreen, not a substitute for physical QA.
4. For a financially enabled build, run a controlled Testnet lifecycle
   including wallet authorization, strict direct conversions, receipt and
   holdings reconciliation, stop, expiry, failed and uncertain submissions and
   restart recovery. Do not opt in to Mainnet manual orders and keep Mainnet flags disabled until independent security and
   compliance decisions. Testnet and Mainnet signing are entirely separate.
5. Owner approves promotion and public distribution after evidence review.
   The candidate workflow never publishes to a package registry or creates a
   release automatically. Do not change the release version or promote to
   stable solely on mocked or offline tests. A tested public-monitoring
   candidate is not a verified live trading release.

The repository still requires independent security review and credential
rotation/recovery assessment for any historically exposed keys. No new
financial transaction is required to test the order-book fix.

## Source and physical-device acceptance

The source distribution must include the complete test harness, especially
`test/conftest.py`, which isolates preferences and prevents test access to the
real operating-system credential vault. CI verifies every test/helper file
against the checkout, rejects unsafe archive paths and executes the regression
suite from the unpacked source archive using the same 80% gate.

To verify credential storage on a real Windows, macOS or Linux desktop, install
the reviewed candidate in an isolated Python environment, then run the
following in the checkout using that environment:

```text
python test/check_device_vault.py --check
```

This opt-in check temporarily stores a fresh, unfunded Testnet key in the OS
vault, reads it, and removes it. It prints no secret key, accesses no existing
wallet, makes no network request, and submits no transaction. A missing vault
or failed round trip/deletion is not a pass. On a failure, follow the stated
disposable-entry cleanup instruction; never use a real wallet for this test.
This does not replace visual login, session-expiry and trade-lifecycle testing.
