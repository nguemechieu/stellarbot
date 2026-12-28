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
  Observed balances and order values are indicative. No automatic sizing or assumed spendability.
  Missing or partial SDK depth falls back to the exact validated direct Horizon book; an actually empty book stays empty.
- Select Buy/Sell and **Market** or **Limit**, enter the base quantity, and
  submit via the explicit Place action. Limit accepts a manual price or an exact
  current bid/ask copied once. Market displays a fresh issuer-qualified book
  price plus the selected slippage cap and maximum spend/minimum received.
  An atomic market conversion leaves no resting offer; a limit may rest.
  The app constructs and signs internally, with no raw XDR or second
  confirmation. Exact assets, reserve, trustline, available balance, fee,
  sequence, expiry, signatures and pending-hash checks remain. Mainnet requires
  its existing opt-in; offline or retired sessions cannot execute.
- The right-hand Market flow pane switches between the order book and
  public recent market trades. The lower activity dock contains current
  bot activity, account open offers, trade history and wallet assets.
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


## Comfortable desk controls

Use **Hide navigation** in the terminal header to reclaim the sidebar width;
**Show navigation** or Ctrl+L restores it. Other workspaces keep their normal
navigation. Use the always-accessible **Panels** menu to hide/reopen charts, the watchlist,
market flow, ticket or account activity; **Reset panel layout** restores the
full desk. Drag the horizontal and vertical splitter handles to resize.
Use **Move docked panels** to reorder the four horizontal panels; drag chart tabs
to reorder them. The condensed controls and chart Tools menu maximize working
space without hiding order readiness or price/balance information.
Exact account/network preferences preserve panel visibility, order, sizes and the
selected market-flow tab without persisting order amounts/prices.
Alt+1–4 activate the four layout presets, Ctrl+F opens market search, Alt+B
opens the book, and Alt+T opens recent trades. These shortcuts only navigate;
none places an order. Numeric depth/tape columns use right alignment without
changing exact values. Bot activity surfaces the current scoped status and
the existing Stop bot and execution monitor workflows; it does not infer
fills or settled orders from bot signals.

Choose **Float Charts**, **Float Watchlist**, **Float Market flow**, **Float
Order ticket**, or **Float Account activity** in Panels to move the existing
panel into a native, independently resizable desktop window. For individual
charts, right-click a chart tab and select **Float chart**, or choose **Float /
dock active chart** in Tools or Panels. Multiple charts can be open side by
side; the original chart tab remains a placeholder while its chart is detached.
The chart's **Use market in order ticket** action explicitly selects its market;
merely opening a chart window never changes a prepared order.

Close a floating window or choose **Dock panel** / **Dock chart** to restore
the same widget. Floating windows are scrollable when needed, particularly the
order ticket at smaller screen sizes. Positions and sizes are account/network
scoped and clamped to a connected monitor on the next detach. Switching
workspaces, logging out, or selecting a layout preset returns every floating
panel and chart to the desk. No duplicate ticket, signer, bot or data feed is
created. Floating windows reopen only on explicit request. Docked order and
visibility are remembered, but order quantities/prices and authorizations are
not. Display layout never changes the existing signing, order or risk controls.
