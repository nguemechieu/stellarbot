# Portfolio exposure and risk

Open **Risk Management → Portfolio exposure and risk…** after connecting an
account. Choose the quote asset (native XLM or exact `CODE:PUBLIC_ISSUER`),
refresh account data when needed, then select **Calculate exposure**.
The original paper research limits and metrics remain separate and unchanged.

The dialog uses the current session's account snapshot and already collected
pool evidence, then the existing bounded Stellar SDEX watchlist reader. It
uses the selected network's Horizon endpoint, checks network and market
identity, and retains ledger/timestamp provenance. It performs no signing,
transaction submission, or risk-setting changes.

- Positive direct balances plus each pool's proportional reserve withdrawals
  (rounded down to seven decimals) are aggregated by exact native/issuer
  identity. The LP share token itself is not valued again. Pool shares must
  match the captured account and canonical pool ID. Missing, invalid or stale
  reserves mark exposure incomplete. Pool and account observations are
  separate as-of observations, not an atomic on-chain snapshot.
- Quote holdings are marked at one quote unit. Other assets use a fresh
  two-sided direct SDEX midpoint, not a last trade or executable quote.
  No symbol-only, USD peg, bridge, or alternate-venue inference. At most
  eight distinct non-quote assets are checked per scan (deterministic exact
  identity order); others are explicitly unscanned.
- Priced subtotal excludes unresolved values rather than treating them as
  zero. Complete gross total and concentration (largest asset weight and
  HHI, sum of squared weights on a 0–1 scale) require every positive holding
  to be priced and every held pool resolved. No mark is published after the
  evidence expires (120 seconds), account changes, or the session disconnects.
- The illustrative stress loss is 10% of the complete marked non-quote
  exposure, with quote units held constant. It is not VaR, prediction,
  liquidation estimate or historical performance.
- Direct buying/selling liabilities and authorization are displayed separately
  for positive holdings. Gross exposure is not spendable balance or net
  equity: reserve requirements, outstanding orders, debt, fees, trustline
  restrictions and market depth can affect what can be traded. No P&L,
  cost basis or historical return is inferred; use the existing liquidity
  and paper research workspaces for their separate evidence.

