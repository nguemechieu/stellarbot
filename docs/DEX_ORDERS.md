# DEX limit orders and offer management

Open **DexCharting** for the integrated DEX terminal, or **Order book** for the standalone market-depth view. Select an exact market and choose **Limit buy** or **Limit sell**. Switching between chart tabs synchronizes the embedded depth pane to the active exact market. The metric strip shows the last completed candle close and change across the displayed candle window, not a live last-trade ticker. Depth can be hidden for chart focus.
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
- Sign in with the optional matching secret and enable local signing. In the
  integrated desk, select Buy or Sell, enter the base quantity and limit price,
  then click **Place limit buy/sell**. That click authorizes exactly those terms:
  fresh preflight, internal envelope construction, signing, atomic journal
  reservation and submission occur without a second dialog confirmation or
  any raw XDR entry/copy. The standalone order book opens the same compact
  order form for quantity and price before its Place action.
- An expired/replaced session, missing signing authority, unsupported network,
  inadequate balance, pending hash or disabled Mainnet opt-in blocks placement.
  Uncertain submission remains pending; check the ledger instead of resending.
  Amendment and cancellation retain their separate exact-review workflow.
  The existing shared journal and exact-envelope validation are used.
- Transaction confirmation means an operation was included successfully, not that the
  order was fully filled. Refresh Active Offers and Trade History to inspect subsequent
  fills; a resting offer does not expire with the transaction. Offers can be filled by
  counterparties between preparation and inclusion. Stellar does not provide an atomic
  compare-and-swap on an offer's previous remaining quantity.

Manual market orders, arbitrary path-payment routing, independent fill-level
reconciliation and continuous streaming market depth are not enabled by this change. See [automated bot execution](BOT_EXECUTION.md) for the separate bounded direct-conversion workflow.
The order book retains its existing asynchronous periodic refresh.

References:
- https://developers.stellar.org/docs/learn/fundamentals/transactions/list-of-operations
- https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/offers/object
