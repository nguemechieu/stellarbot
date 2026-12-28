# Stellar DEX terminal

The original **DEX terminal** (DexCharting) frame follows the desktop adaptation of
TradeAdviser's Stellar trading desk: searchable market/watchlist rail, chart tabs,
order book, one funded-spot order ticket, and a lower account activity dock.
Panels can be hidden or resized. Smaller windows collapse the market rail and
depth initially and scroll rather than squeeze controls into each other.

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
- Buy/Sell opens the existing wallet review dialog; the same exact-asset,
  reserve, trustline, available balance, fee, sequence, expiry, signature and
  outstanding-transaction checks apply. Mainnet submission still requires
  the existing explicit opt-in and user-confirmed exact signed XDR, using the optional time-limited local session or an external wallet. Offline and retired
  sessions cannot open the ticket for execution.
- The activity dock distinguishes public recent market trades from the
  account's open offers, its recent trade history and wallet assets.
  Offer management and execution monitoring are the original workflows.
  The recent tape verifies the exact pair and ledger freshness using the
  existing market intelligence reader. Provider side is not aggressor
  classification.

No financial operation is submitted by selecting a market, a chart, a book
price, or the order ticket. The public login flow, original frame identifiers,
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
