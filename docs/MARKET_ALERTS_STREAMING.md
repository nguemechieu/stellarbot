# Stellar market watchlist: local alerts and streaming

## Using this workspace

Open the existing DEX Market Watchlist. Choose an exact pair, including issuer
for every issued asset (native XLM is distinct). Refresh reads current
top-of-book data; optional 60-second polling sweeps at most eight pairs.

Select a row and choose **Stream selected**. This reads only that market's
Horizon order-book Server-Sent Events (SSE). No wallet credentials, order
submission, trading bot or signing path is involved. Other rows explicitly
show that they are not scanned; polling and streaming never run concurrently
within this dialog. Stop or close the dialog to cancel. If Horizon cannot
verify the network and a fresh ledger, does not serve SSE, or the bounded
stream window ends, the application offers polling or manual refresh instead.

The stream attempts at most three connections, with 1- and 2-second reconnect
delays and finite connection/read timeouts; each event window is at most
45 seconds (plus in-flight I/O). Responses and line/event sizes are bounded.
The verification ledger is obtained before each connection and is not
represented as an exact per-event ledger. The observation timestamp is local
receipt time in UTC. Data older than 120 seconds is not presented as current.
GUI delivery is sampled at most once per second; this isn't a lossless feed,
trade tape, execution quote, or guarantee of real-time market completeness.

## Alerts

Select a watchlist market, choose midpoint or spread (basis points), and
set a threshold and inclusive crossing direction. Up to 32 rules are
persisted locally under the existing watchlist settings namespace, separately
for each connected account and network. The exact asset issuer is part of
the rule. The first valid observation establishes state, subsequent threshold
crossings produce local notifications in the watchlist; repeated observations,
wrong networks, invalid data, and stale evidence do not trigger. Up to 100
recent event messages are displayed during the session. Alert rules persist,
but event history and crossing baseline do not survive closing/restarting.
Removing a watchlist market pauses its rules until the market is added again.
There is no unattended background scanning, push notification, or financial
execution. Thresholds are observations, not recommendations.

## Provider evidence

- Official documentation: [Retrieve an Order Book](https://developers.stellar.org/docs/data/apis/horizon/api-reference/retrieve-an-order-book)
  documents streaming support and exact asset filters.
- 2026-12-28 UTC public mainnet probe for XLM / USDC issued by
  `GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN`:
  HTTP 200, `text/event-stream; charset=utf-8`, an `event: open` handshake and
  three changing order-book events. Python parser also decoded and validated
  an actual two-sided event. The independent ledger preflight returned
  provider unavailable in this environment, so the full guarded stream
  returned fallback rather than publishing an unverified snapshot.
- No live order, signing, transaction, wallet balance, or provider credential
  was used for this probe.

## Regression checks

`QT_QPA_PLATFORM=offscreen python -m pytest -q test/test_market_alerts_streaming.py test/test_market_watchlist.py`

Coverage includes actual protocol framing, heartbeats, multipart chunks,
bounded event size, network/issuer identity, response media type, finite
retries, cancellation, thresholds, equality, deduplication, stale or crossed
books, persistence and network isolation, and the original watchlist dialog.
