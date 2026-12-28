# Release candidate 1.1.0rc1

| Feature | State |
|---|---|
| Original Login, Home and 16 frame navigation | Restored; synthetic public-session integration tests; physical user acceptance pending |
| Desktop public account monitoring | Automated local GUI and mocked Horizon observations; physical Windows/Linux and real network evidence pending |
| Network-scoped Stellar public addresses | Validated checksum; Testnet default, Mainnet observation only |
| Balances and trustline state | Issuer / pool-aware decimal validation; not spendability evidence |
| Original SmartBot controls | Restored for read-only MACD/RSI research; no verified live signing or execution |
| Manual transfers and trustline changes | Existing controls preserved but disabled pending verification |
| Wallet creation / signing / recovery | Blocked pending independent security design and Testnet proof |
| Offline MACD/RSI research and funded-spot paper simulation | Implemented, deterministic synthetic regression tests; real dataset provenance, benchmark/walk-forward verification pending |
| Desktop paper research workspace | Implemented, actual GUI entrypoint tested offscreen; physical device and real dataset validation pending |
| Horizon historical import | Actual Mainnet network and ledger bounds, 48 hourly XLM/USDC candles with zero missing buckets verified; licensing and independent data integrity review still pending |
| Other existing indicators and research tools | Preserved legacy source; not shipped until individually validated |
| Packaging and deployment | Wheel and source distribution; CI Linux and Windows matrix, Docker offscreen smoke. No publish or deploy |
| Credentials | Potential historical exposure. Rotation and history review required by owner |
| Third-party news / Telegram | No default keys; legacy outbound actions disabled. Reauthorization and consent needed |

Release acceptance: confirm CI on the exact commit, clean dependency audit, installed-wheel smoke, physical desktop tests, then owner review. A future trading release additionally needs execution lifecycle, funds/reserve/trustline preflight, precise assets, user-authorized signing, durable idempotency, confirmed settlement and controlled Testnet rehearsal. Never lower gates or treat paper signals as orders. Do not publish this candidate without approval.


## Live trading acceptance target

The final application must be capable of reliable, wallet-authorized live Stellar trading; research and public observation are foundations, not a substitute. Release in verified stages: exact issuer-qualified asset selection and current funded balances/reserves/trustline eligibility; deterministic price-bounded order review and network/expiry binding; secure independent wallet signing and explicit session/mandate constraints; durable transaction identity and no automatic replay on uncertain submission; reconciliation against finalized Horizon records plus restart/recovery tests; controlled Testnet lifecycle then separately approved Mainnet activation. No secret credentials in logs, Git history, settings, QR codes or analytical messages. A successful simulation or public market-data read does not verify financial execution. No promise of zero bugs or profit is made.



## Workspace modernization

The existing Login, Home, Dashboard, sixteen original frames, Preferences, Help and About are modernized in place. Dummy trades/metrics, duplicate ledger placeholders, and duplicate child-chart add/remove controls have been retired. Account and public history views now consume session-scoped Horizon observations; public Mainnet check of the USDC issuer account on Dec 28 02:07 UTC returned 2 balances, 50 transactions, 50 effects, 1 offer, 50 payments, 50 trades, 25 ledgers and 100 market assets; the account had zero liquidity-pool shares. Pool valuation is a proportional reserve estimate, not executable proceeds or P/L. Financial controls are clearly labeled as review; signed transaction execution, wallet creation/recovery, trustline mutation and actual settlement remain separate release blockers.

An independent read-only Mainnet XLM/USDC probe also verified the exact order-book base and issued counter, 20 observed bid levels and 20 ask levels, and a complete 48-hour one-hour candle window. No wallet signing or financial submission was involved.
