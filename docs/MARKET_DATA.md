# Horizon historical market data

StellarBot's public data importer is separate from trading and settlement. It never signs, creates accounts, moves funds or imports private keys.

## Download a dataset

Provide native `XLM` or an issued asset as `CODE:PUBLIC_ISSUER`. Choose the correct network, interval in seconds, and UTC Unix-second start and exclusive end aligned to that interval. For example, verify the asset issuer on the relevant network before replacing the placeholder below:

```bash
stellarbot market-data --network mainnet --base XLM --quote USDC:PUBLIC_ISSUER \
  --interval 3600 --start 1798243200 --end 1798416000 \
  --output candles.json --receipt coverage.json
```

This example is Dec 26–28, 2026 UTC. The placeholder must be replaced with the exact checksummed issuer. Use Testnet for test data, Mainnet only for public observations. Choose fresh filenames, or the importer refuses to overwrite them. Windows PowerShell users can enter the command on one line.

When coverage is validated, open `candles.json` in the desktop Paper Research workspace, choose cutoff equal to the supplied end, and run paper research (or use `stellarbot research`). The separate receipt records provider hostname, exact pair, requested and underlying intervals, before and after ledger bounds, bounded response hashes, missing bucket counts and exact dataset SHA-256. The offline loader labels a reopened file user-supplied/unverified, since a local file or receipt can be modified by its owner; it does not infer authorization from the receipt.

## Data integrity

- Uses SDF Horizon fixed mainnet/testnet HTTPS hosts and verifies network passphrase. Retained oldest and latest ledger IDs from root are retrieved directly and their close timestamps must cover the requested window both before and after acquisition.
- Native Horizon 1m, 5m, 15m, 1h and 1d resolutions. 4h is derived only from four complete 1h buckets; no 4h provider capability is claimed. Maximum 5,000 underlying provider buckets and minimum 35 research candles.
- Disjoint half-open windows of up to 200 provider buckets, exact millisecond boundaries and echoed query scope. Never follow pagination URLs. A live probe confirmed subtracting one millisecond from an aligned end loses the last bucket, so exact exclusive ends are used.
- Validate trade count, OHLC, finite decimal base and counter volume, precise issuer and network, completed intervals, duplicates, order, missing buckets, and clock bounds. No interpolation: missing intervals may legitimately contain no trades or reflect retention/provider failure; neither condition is reconstructed as a zero-volume candle.
- Bounded response sizes and acquisition time; transient provider issues stop safely. The coverage receipt reports missing counts/sample if all pages returned, or an explicit blocked reason if a request could not finish. No partial successful dataset.
- Coverage report is provider-response evidence, not signed source attestation, an independent issuer confirmation, or redistribution licensing. Do not publish market datasets until rights are validated. No real orders are submitted.

## Evidence

Read-only actual Mainnet XLM/USDC issuer-qualified test, Dec 26 00:00 to Dec 28 00:00 UTC: **48 of 48 hourly candles**, zero missing, network passphrase and retained ledger bounds verified; accepted by offline research parser. This is market-data acquisition evidence, not proof of an executable quote, wallet funds, or on-chain settlement.

Provider documentation: [Trade aggregations](https://developers.stellar.org/docs/data/apis/horizon/api-reference/list-trade-aggregations), [Object fields](https://developers.stellar.org/docs/data/apis/horizon/api-reference/aggregations/trade-aggregations/object), [Horizon history retention](https://developers.stellar.org/docs/data/apis/horizon), [resolution constants](https://github.com/stellar/go/blob/master/clients/horizonclient/main.go).
