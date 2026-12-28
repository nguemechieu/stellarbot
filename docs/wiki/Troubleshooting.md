# Troubleshooting

[Documentation home](Home.md)

| Symptom | Safe next step |
| --- | --- |
| Account is unavailable | Confirm the selected network and public address, then refresh. An unavailable balance is not zero. |
| USDC or another token appears missing | Use the wallet strip or exact asset table. Confirm the full issuer, not just asset code; check authorized trustlines. Do not create a substitute trustline for an unknown issuer. |
| Order book or trade tape appears empty | Open the **Order book** or **Activity / history** preset and refresh the selected exact market. Distinguish verified empty books from stale or failed provider reads. A stale book must not populate an executable field. |
| Order cannot place | Check the active signing session, network, supported exact price, funded available balance, liabilities, trustline, reserves, and pending operation status. Do not relax those checks. |
| Session expired | Sign in again only if you choose to authorize further operations; a previously submitted transaction must first be reconciled. |
| Transaction does not appear / response is uncertain | Preserve the public hash; open **Activity → Transactions → Execution monitor** and wait for independently verified ledger evidence. Do not resubmit, even after a browser/app restart. |
| Confirmed transaction but no full fill | Inspect Active Offers, Trade History and the exact balance change. Ledger success does not guarantee a fill. |
| Desktop fails at startup | Verify the official artifact, Python version, pinned dependencies and required Qt system libraries. Run `stellarbot --smoke-test`; report the version and operating system, not secrets. |

## Reporting a problem

Include app version, operating system and Python version, selected network, time, exact error message (redact sensitive values), steps to reproduce, and whether the operation was observation, paper research, authorization or submission. For a financial issue retain the public transaction reference privately for reconciliation, and share only what is needed. Do not attach wallet settings, signed or unsigned envelopes, seeds, tokens, recovery material or personal information. Use [GitHub Issues](https://github.com/nguemechieu/stellarbot/issues) for non-sensitive reproducible bugs; report security vulnerabilities privately per [Security](../../SECURITY.md).
