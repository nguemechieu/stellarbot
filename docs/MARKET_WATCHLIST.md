# DEX market watchlist and cross-asset trading

Open **DexCharting → Watchlist**. The terminal catalog preserves the original
account-derived markets, then adds both directions for distinct exact assets
from up to 24 catalog assets. This includes issued/issued pairs such as
BTCLN/USDC when the account-derived catalog contains those assets. The legacy
automated bot universe is unchanged.

For a market outside the catalog, add its exact base and quote identities:
`XLM` for native XLM, or `CODE:PUBLIC_ISSUER` for an issued Stellar asset.
Do not assume identical symbols refer to the same asset. Symbols remain compact
in the market display, and issuer identities are available in tooltips, custom
entry, and transaction review. No issuer is guessed from a ticker.

Select up to eight markets; the preference is saved locally by network and
public account. Open a selected market to route its exact pair into the chart,
synchronized depth and existing limit order workflow. Authorized trustlines
and funded balances are still required to prepare an order. The selected
market may have no book liquidity. This does not guarantee a fill.

Refresh (or optionally enable the 60-second polling control) to read one
bounded public sweep. The sweep verifies network and fresh latest-ledger
evidence, then requests one bid and one ask per market with issuer-qualified
query parameters. The price is parsed from Horizon's rational representation.
Midpoint = (best bid + best ask)/2; spread in basis points = (ask − bid) /
midpoint × 10,000. Sorting by spread only ranks current two-sided books
by that metric; it is not a trading recommendation.

One-sided, empty, crossed, stale, unavailable and unscanned books are explicitly
marked. Stale values and unreliable midpoint/spread values are suppressed.
Reads are asynchronous and no requests are made offline. A 45-second scan
budget stops starting new requests; an in-flight bounded request can finish
after that deadline. Results are sequential observations, not atomic cross-market
quotes. No on-chain transaction is created by the watchlist.

Reference: https://developers.stellar.org/docs/data/apis/horizon/api-reference/retrieve-an-order-book
