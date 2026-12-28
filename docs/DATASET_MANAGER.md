# Desktop historical dataset manager

Open **Tools → Paper Research → Download dataset**. Select Stellar mainnet or
testnet, native XLM or exact CODE:PUBLIC_ISSUER for each leg, timeframe, and
aligned start/end UTC. Defaults are XLM/USDC on mainnet, one-hour candles, the
most recently completed 48-hour window. The importer requires retained ledger
coverage and 35–5,000 underlying provider buckets (4-hour candles use hourly
buckets). Missing, duplicate, unfinished or invalid candles block export.

Choose a new local JSON filename (for example dataset.json). The manager saves
the exact research-compatible candle bytes and a separate dataset.coverage.json.
No existing dataset or receipt is overwritten. If a save fails after the receipt
has been published, the receipt is retained as evidence and the user must choose
a fresh name. Successful export selects the dataset and UTC cutoff in Paper
Research; running the experiment remains a separate user action.

Coverage validates provider responses and candle continuity, not independent
issuer identity, redistribution rights, or profitable strategy performance.
No credentials or signing are required.
