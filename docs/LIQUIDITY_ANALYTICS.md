# Liquidity portfolio analytics

Open **Liquidity Pool → Portfolio analytics → Refresh history**. This performs
only public Horizon reads on the selected network/account.

- The bounded scanner walks descending account-effect pages (up to 2,000
  effects, 50-second history scan budget), validates the account and advancing
  cursor, and stops at the current account incarnation's creation effect.
- Deposit and withdrawal amounts and share quantities are taken from the
  exact Horizon liquidity-pool effects. Canonical pool identity is checked
  against its issuer-qualified reserves. Issuer revocation is surfaced
  separately; claimable-balance redemption is not modeled.
- Current pool-share balances and the newest account-effect cursor are
  re-read. A changed, partial, malformed or unreconciled history blocks cost
  basis and P&L instead of substituting zero. Current reserve estimates are
  separate observations, not guaranteed executable quotes. At most 20
  account pool observations are fetched.
- Basis uses weighted-average share accounting in the original two reserve
  units. Modeled cost, gross realized/unrealized P&L and value use each
  pool's own canonical reserve-B units via its recorded reserve ratio (or the
  actual redeemed ratio for a final empty-pool withdrawal). These are modeled
  pool-rate estimates, not independent market prices, tax lots or dollar
  amounts. Network fees are excluded. No aggregation across different quote
  assets is performed.
- LP vs hold compares current proportional reserves to the remaining
  weighted-average contributed asset quantities at the current observed pool
  ratio. This includes effects of fees and rebalancing and is **not** isolated
  earned fees or pure impermanent loss. Exact fee attribution, independent
  time-series prices, claimable-balance settlement and tax reporting are
  future work.
- Export JSON saves the account, network, observation time, ledger, event
  cursors, state, exact asset identities, totals and modeled estimates.
  It never overwrites an existing file.

History availability is limited by Horizon retention and the scan budget.
Provider observations are not independently signed attestations.

References:
- https://developers.stellar.org/docs/data/apis/horizon/api-reference/retrieve-related-effects
- https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/accounts
- https://developers.stellar.org/docs/data/apis/horizon/api-reference/structure/pagination/page-arguments
