# Stellar DEX terminal

The original **DEX terminal** (DexCharting) frame follows the desktop adaptation of
TradeAdviser's Stellar trading desk: searchable market/watchlist rail, chart tabs,
order book, one funded-spot order ticket, and a lower account activity dock.
Panels can be hidden or resized. Smaller windows collapse the optional market rail
and scroll rather than squeeze controls into each other.

- Markets retain exact base and quote issuer identities. Use the watchlist
  manager to add custom markets, scan, configure alerts, or stream selected
  markets; the rail reads the same account/network preference.
- Selecting or reversing an active market updates the chart, public book,
  recent market trades and order ticket. A pair change clears quantity and
  price. Derived chart types still share their source candle evidence.
- The chart supports completed 5m, 15m, 1h, 4h and 1d windows, subject to full
  provider coverage. Technical analysis is launched for that exact pair.
- Click a fresh book level to populate the limit price, not to place an order.
  Observed balances and order values are indicative. No automatic sizing,
  market orders, or assumed spendability are added.
- Select Buy/Sell, enter the quantity and limit price, then click **Place limit
  buy/sell** to submit immediately with the authorized local session. The
  app constructs and signs the envelope internally; no raw XDR or second
  confirmation appears. The exact-asset, reserve, trustline, available balance,
  fee, sequence, expiry, signature and outstanding-transaction checks still
  apply. Mainnet requires its existing opt-in; offline or retired sessions
  cannot execute.
- The activity dock distinguishes public recent market trades from the
  account's open offers, its recent trade history and wallet assets.
  Offer management and execution monitoring are the original workflows.
  The recent tape verifies the exact pair and ledger freshness using the
  existing market intelligence reader. Provider side is not aggressor
  classification.

No financial operation is submitted by selecting a market, a chart, a book
price, or the Buy/Sell side selector. Only the explicit Place action submits. The public login flow, original frame identifiers,
SmartBot and mainnet/autonomous execution gates are unchanged.

The desk now uses a compact amber-accented terminal header and Market desk,
Chart focus, and Order flow presets. The watchlist includes the selected
completed candle window and a bounded **Watch selected market** action.
The persistent wallet strip shows native XLM and each USDC issuer separately,
regardless of the current market or Buy/Sell direction. Use **All wallet assets**
to open the original account table or **Refresh balances** to refresh the
existing account observation. The ticket shows both legs of the selected pair.
These are observed balances, never spendable amounts; missing trustlines,
provider failure, stale evidence, and actual zero are distinct. A refreshed
trustline catalog is discovered without changing the active chart or ticket.

The order book uses Horizon's exact rational price even when the decimal
representation rounds to zero. A non-terminating rational is visible but is
not silently rounded into a financial instruction. A failed refresh keeps
only the selected market's prior observation with a visibly stale status and
disables price selection; changing pairs immediately clears prior rows.
Market trade history verifies ordered ledger evidence and retries a lagging
ledger metadata observation at most once. The lower activity pane has
independent scrolling, always reachable tabs, and an Activity focus preset.
On a narrow display, only the optional watchlist may collapse automatically;
the Order book and Activity presets remain reachable outside the desk scroll.
