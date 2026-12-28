# DEX Market/Limit orders and offer management

Open **DexCharting** for the integrated DEX terminal, or **Order book** for the standalone market-depth view. Select an exact market, Buy or Sell, and the Market or Limit order type. Switching between chart tabs synchronizes the embedded depth pane to the active exact market. The metric strip shows the last completed candle close and change across the displayed candle window, not a live last-trade ticker. Depth can be hidden for chart focus.
The displayed pair uses token symbols; the order ticket and submission progress display the full issuer-qualified assets.

- Both sides enter base quantity and quote units per base. A buy uses Stellar's
  ManageBuyOffer (base amount to buy), while a sell uses ManageSellOffer (base amount to sell).
  The price is encoded as an exact Stellar rational; unrepresentable prices are refused.
- Preparation checks network, fresh ledger, account sequence, trustline authorization,
  funded spending balance, existing liabilities, receiving capacity, XLM fee and potential
  new offer reserve. These checks are observations, not a guarantee of execution.
- **Active Offers** permits amendment and cancellation of a selected account-owned
  offer. The exact offer is re-read and matched to the selected snapshot.
  Amendment uses the remaining selling amount and buying units per selling unit;
  the old offer's liabilities are not credited during preflight, so some otherwise
  valid replacements may be refused. Cancellation removes only any surviving remainder.
- Sign in using the matching secret and the clearly labeled **Sign in and trade** button on the selected network. This one sign-in authorizes manual Buy, Sell, Amend and Cancel clicks during the active local session. A public-only login remains watch-only. If the signer was locked or expired, use **Enable trading** in the existing workspace; the active chart and order terms are preserved. Mainnet trading sign-in explicitly authorizes real asset operations; bots and other wallet operations retain separate controls.
- Click **Place market/limit buy/sell** after entering terms. Preparation, exact signing, journal reservation, submission and ledger observation take place in the background. The button shows progress and prevents another click. A confirmed ledger operation refreshes wallet and account activity without opening a receipt modal. Failures and uncertain results appear inline and never trigger automatic retry. Detailed public hashes, fees, expiry, exact intent and observed results remain in the Execution Monitor or account activity; confirmation is not proof of fill.
- Select an account-owned offer and click **Cancel selected** to cancel its remaining amount, or **Amend selected** to enter new amount and price in a compact edit form. The Apply click authorizes the exact amendment, not another financial action. Previous offer state is re-read and verified; the same signer, pending journal and fresh sequence/threshold checks apply.
- An expired/replaced session, missing signing authority, unsupported network, inadequate available balance, or pending transaction blocks placement. **Check outstanding transaction** performs read-only inline reconciliation even from a watch-only session. Do not retry an uncertain result. Raw XDR and secret keys are never requested by the trading ticket.
- Transaction confirmation means an operation was included successfully, not that the
  order was fully filled. Refresh Active Offers and Trade History to inspect subsequent
  fills; a resting offer does not expire with the transaction. Offers can be filled by
  counterparties between preparation and inclusion. Stellar does not provide an atomic
  compare-and-swap on an offer's previous remaining quantity.

## Market orders and current-price limits

- **Market:** select the side and base quantity. A fresh quote comes from the
  exact issuer-qualified Horizon order book and verified ledger, not a chart
  candle or stale last trade. Buy uses the best ask; sell uses the best bid.
  Select maximum slippage (0.10%, 0.25%, 0.50% or 1.00%; default 0.50%).
  Review the maximum quote spend or minimum quote received and click
  **Place market buy/sell**. The local signing session uses an atomic
  direct self-conversion (strict receive for buy, strict send for sell)
  with a short expiry. It either executes within the visible aggregate bound
  or fails; it never leaves a resting offer. Top-of-book is not a guaranteed
  fill and reserves, fees, trustlines, liquidity and authorization still apply.
- **Limit:** enter your own limit price, or use **Use current ask/bid** to
  populate it once. An exact Horizon rational such as `2/3` is accepted
  without approximation. The copied value does not chase the market.
  A buy can execute at or below its limit and a sell at or above its limit;
  the remainder may rest on the book after logout. A limit is not a stop order.
- Market evidence expires within 30 seconds and is invalidated on changing
  pair, side or order type. Refresh when needed. A book with no relevant
  side blocks market execution; no fallback to candles, invented quotations
  or an unrelated market. If SDK data is unavailable or one-sided, the exact
  direct REST order book is tried; the UI never merges different observations.

Arbitrary path-payment routing, independent fill-level reconciliation and
streaming market depth are not enabled. See [automated bot execution](BOT_EXECUTION.md)
for the separate bounded autonomous conversion workflow.

References:
- https://developers.stellar.org/docs/learn/fundamentals/transactions/list-of-operations
- https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/offers/object
