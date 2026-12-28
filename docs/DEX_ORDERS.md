# DEX limit orders and offer management

Open **DexCharting** for the integrated DEX terminal, or **Order book** for the standalone market-depth view. Select an exact market and choose **Limit buy** or **Limit sell**. Switching between chart tabs synchronizes the embedded depth pane to the active exact market. The metric strip shows the last completed candle close and change across the displayed candle window, not a live last-trade ticker. Depth can be hidden for chart focus.
The displayed pair uses token symbols; the order review displays the full issuer-qualified assets.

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
- Review unsigned XDR, confirm using the opt-in time-limited local signing session, or sign and submit externally.
  The existing shared pending-hash journal and exact-envelope validation are used.
  Mainnet application submission requires the existing explicit opt-in.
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
