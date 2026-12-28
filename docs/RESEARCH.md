# Offline paper research

StellarBot evaluates the versioned `stellarbot-macd-rsi-v1` strategy using a local JSON dataset. It does not contact an exchange, wallet or Horizon. The output is deterministic hypothetical research, never an actual trade or profit guarantee.

## Dataset contract

One file contains one ordered, issuer-qualified market. Every numerical price/volume is a **decimal string** and every timestamp is an integer Unix second (UTC). Example shape (one illustrative candle only; actual files must contain 35–50,000 contiguous completed candles):

```json
{
  "network": "testnet",
  "base": {"code": "XLM", "issuer": null},
  "quote": {"code": "TEST", "issuer": "<valid public issuer address>"},
  "interval_seconds": 3600,
  "source": "provider, dataset version, retrieval date and license",
  "candles": [
    {"open_time": 1767225600, "open": "1", "high": "1.1", "low": "0.9", "close": "1.05", "volume": "100"}
  ]
}
```

Replace the illustrative issuer placeholder with the actual asset issuer. Use `null` only for native XLM. Equal code with different issuer means different asset. Volume is in **base units**. Allowed intervals: 60, 300, 900, 3600, 14400, 86400 seconds. Cutoff is explicit and cannot be in the future: each open time plus interval must be at or before `--as-of`. The engine rejects gaps, duplicates, out-of-order bars, wrong addresses, non-finite/invalid prices, missing volume, inconsistent OHLC, unsupported metadata, and unfinished candles. Maximum input 16 MiB. No gap filling or future data assumptions.

The source string is a declaration, not proof of licensing or provenance. Retain the original provider receipt and permission outside the app; reports label input `user_supplied_unverified`. Historical age is determined by the report's first/last timestamp and cutoff; old history is allowed for research, not live quotes.

## Obtain real public candles

Use the [Horizon market data guide](MARKET_DATA.md) to acquire a complete issuer-qualified dataset and separate coverage receipt before opening it here. Historical data is public read-only; an imported file still does not independently authenticate its provenance or supply execution authority.

## Desktop research workspace

Open **Paper Research** from the account monitor. Browse to the local JSON dataset, choose the UTC evaluation cutoff, then enter the same fee, slippage, funded cash and risk settings described below. Select **Run paper research**. The operation runs in a bounded background worker; **Cancel** discards partial evidence. Changing inputs clears previous metrics and disables export until a fresh validated report exists. Results show marked equity, return, drawdown, fees, remaining base position, exact issuer/network and dataset/configuration hashes, and at most 500 recent hypothetical fills. The plotted preview preserves extrema by time bucket; the full equity curve and all simulated fills are included in **Export JSON report**. Export requires an explicit filename in a writable local directory (existing files are not overwritten).

## Running and preserving a report

```bash
stellarbot research --dataset candles.json --as-of 1767373200 \
  --initial-cash 100 --fee-bps 30 --slippage-bps 20 \
  --max-exposure 0.25 --drawdown-limit 0.10 --volume-participation 0.01 > report.json
```

Use the actual dataset cutoff. On Windows PowerShell, use a single line. Invalid input exits with code 2, a reason on stderr and no successful JSON report. The command writes only to stdout; redirect it explicitly for a local experiment record.

- Initial cash is quote-denominated (not necessarily dollars).
- Fee and slippage are hypothetical basis points, never provider quotes; each is bounded to 1,000 bps.
- Exposure, drawdown and volume participation are positive fractions up to 1.
- Simulated quantities and quote accounting use seven decimal places, conservatively rounded. The report preserves the raw dataset SHA-256 and canonical configuration/strategy/cutoff SHA-256.

## Strategy and execution semantics

MACD 12/26 with signal 9, EMA recursively seeded from the first close; RSI 14 uses Wilder smoothing. This is a versioned evolution of the legacy MACD/RSI strategy, not an assertion of identical historical results. The first 33 closes cannot produce a signal. Buy requires MACD greater than signal and RSI below 30; sell requires MACD below signal and RSI above 70. Signals are evaluated on completed candles only and cannot execute until the next candle opens. Sell reduces a funded long; no margin, leverage, derivatives or shorting. An existing position blocks a second buy. Maximum quote budget includes fees. Next-open fill price incorporates adverse slippage; position size is capped by previous completed candle volume times participation rather than the execution candle's future volume. Insufficient modeled liquidity or funds means no fill.

Equity is cash plus held units marked to the completed close (not guaranteed liquidation proceeds). Drawdown from peak equity triggers a permanent no-new-exposure circuit breaker and attempts funded reduction at subsequent opens until no position remains; liquidity limits may leave a position. No action is faked at the final close. Fees, signal counts, blocked intents, hypothetical fills, marked equity curve, drawdown and remaining positions are explicit. No-trade result is labeled `no_trades`, not successful breakeven trading.

## Limits and next validation

The model has no executable order book, spread depth, trustline authorizations, account reserve, real network fee, latency, partial actual fill or settlement evidence. It cannot certify a tradable opportunity or be deployed as a live bot. Before wider research release, add authoritative historical dataset acquisition/validation, benchmarks, train/validation/holdout and walk-forward partitions, cost sensitivity and independent calculation checks. Before trading release, implement explicitly authorized signing and independently reconciled Testnet operations.
