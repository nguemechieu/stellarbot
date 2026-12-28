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
- Select **Enable trading** from the connected workspace header or order ticket. No logout, reconnection, chart reset, or order-term reset is needed. If the current network/account signer is still unlocked, approve manual Mainnet orders for its remaining time without re-entering the secret. If you used public-only login or the key was locked/expired, enter the matching secret once into the masked local authorization dialog; a new signer is valid for at most 15 minutes. Mainnet authorization explicitly permits real manual Buy/Sell, never a bot or other wallet operations, and is not saved or set globally. You can alternatively opt in at login. The Place click remains the authorization for each order; other wallet operations retain their separate controls. In the
  integrated desk, select Buy or Sell, enter the base quantity and limit price,
  then click **Place limit buy/sell**. That click authorizes exactly those terms:
  fresh preflight, internal envelope construction, signing, atomic journal
  reservation and submission occur without a second dialog confirmation or
  any raw XDR entry/copy. The standalone order book opens the same compact
  order form for quantity and price before its Place action.
- An expired/replaced session, missing signing authority, unsupported network,
  inadequate balance, pending hash or disabled Mainnet opt-in blocks placement.
  The ticket shows the blocking reason and in-place **Enable trading** action when signing is unavailable,
  and **Check outstanding transaction** even from a watch-only session. Uncertain
  submission remains pending; check the ledger instead of resending. The receipt
  shows confirmed ledger outcome or a specific reason (including spendable amount and reserves);
  it never asks for a secret or XDR. For cancellation of resting offers use the separately
  reviewed offer-management workflow or trusted external wallet.
  Amendment and cancellation retain their separate exact-review workflow.
  The existing shared journal and exact-envelope validation are used.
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
