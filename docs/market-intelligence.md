# StellarBot technical analysis and recent trades

Open the existing **Analysis** frame, then **Technical analysis & recent trades**.
The original SmartBot signal table and paper research remain available. Select a
catalog pair or enter exact assets as native XLM or `CODE:PUBLIC_ISSUER`. All
prices are quote units per base unit; no claim is made about issuer authenticity
merely because an asset appears in the catalog.

## Technical evidence (v1)

The existing bounded Horizon historical data service verifies network passphrase,
ledger coverage, exact issuer pair, complete aligned candle buckets and SHA-256
evidence before analysis. The requested window is 100 candles and excludes the
latest 120 seconds of potential ingestion lag. Gaps cause an unavailable result,
not synthetic or forward-filled prices. The display includes the last completed
close, source provenance and exact input hash. The existing deterministic
MacdRsi implementation supplies 12/26 EMA, MACD, signal and Wilder RSI; additional
calculations use Decimal with local precision 48: 20-close SMA, population
standard deviation Bollinger bands (2σ), 14-period Wilder ATR (initial mean of
true ranges including first high-low), ATR/close, prior-20 base-volume ratio.
A pivot is a strict local high or low with two bars on both sides; confirmation
is timestamped at the second subsequent candle close. Latest confirmed swing
levels describe possible support/resistance reference points, not predictions.
History must be contiguous and all candles finished. A 100-candle fixed window
limits warmup and no retrospective signal is painted onto an earlier timestamp.

## Recent prints and flow

Up to 100 recent Horizon trade records are queried once on demand, independently
of candles. Each row must match exact asset type/code/issuer, have positive
base/counter amount and unique descending ledger-time record identity. The
displayed price is realized counter/base amount, not the original offer ratio.
The reported base-volume totals group by Horizon's seller-side flag; missing
or invalid flags are unclassified. We do not infer aggressor direction, account
identity, full execution depth, or market-wide volume. Sparse markets can return
older trades, clearly timestamped as sample history. Empty evidence is zero
observed sample, not zero market liquidity. Both ledger freshness and
network identity are validated before and after the query. Provider rate limits,
timeouts, response size and time budgets remain enforced by the existing reader.
No pagination URL is followed, no transaction endpoint is invoked, no secret
is needed. Offline mode prevents public requests; switching account/network
discards results. A closed dialog cancels the in-progress operation cooperatively.

Sources: [Horizon trade object](https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/trades/object)
and [trade aggregations](https://developers.stellar.org/docs/data/apis/horizon/api-reference/list-trade-aggregations).
Provider evidence is not independent chain verification or a redistribution license.
