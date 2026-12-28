# SmartBot automated funded spot mode

The original MACD(12,26,9) + RSI(14) research bot remains the default. A separate
**Authorize trading bot** dialog on Dashboard and Strategies starts a bounded
execution mandate with no individual trade confirmation prompts. Select the
exact issuer-qualified market, base quantity, maximum quote value per
conversion, maximum spread/slippage (1–100 bps), attempted conversion count
(1–5), and duration within the 15-minute login signing session. The quote cap
applies per conversion; the maximum quote budget is the cap times the
attempt count. XLM network fee is capped at 100,000 stroops per transaction,
separate from the asset cap. The user authorizes these limits at start.

The bot evaluates only the latest completed 1-hour candle with the existing
MACD/RSI rules. It requires two-sided fresh ledger-verified market evidence,
a spread and price deviation within the mandate, authorized trustlines,
funded balances including liabilities, receiving capacity, fees and reserves.
A balance error or uncertain transaction stops new trading. SELL means a
funded conversion of the base asset, never a short or an unfunded position.

## Transaction design

An automated BUY is a direct Stellar PathPaymentStrictReceive: receive exactly
the authorized base quantity and pay no more than the computed price-bounded
quote amount. SELL is direct PathPaymentStrictSend: spend exactly the authorized
base quantity and receive at least the computed quote minimum. Both destination
and source are the same authorized account; the path is empty and no third-party
recipient or resting offer is created. The ledger may reject either conversion.
Stellar DEX or liquidity pools can satisfy the direct conversion. Unlike a limit
offer, no persistent order can fill after the authorization expires.

The executor verifies the exact prepared envelope and its scope, single
operation, asset identities, amount bounds, destination, fee and ≤30-second
expiry (never beyond the mandate); it refreshes account sequence and current
master signing weight before signing and verifies authority before submission.
A local persistent journal serializes reservation with existing manual wallet
workflows, keeps only public hash/expiry/intent and records the last attempted
candle per exact market. Restart does not replay that candle. A confirmed hash
releases the pending reservation; uncertain or failed submissions stop the bot.
No blind financial retry or automatic restart. Stop, logout, signing lock,
session expiry, network/account change, or budget exhaustion prevents new
submissions. Already transmitted transactions cannot be withdrawn; reconcile
their hashes. A failed transaction may still consume its network fee.

## Mainnet restrictions

Testnet is the development acceptance target. Mainnet requires both
`STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS=1` and
`STELLARBOT_ENABLE_MAINNET_BOT=1`, plus explicit login signing and the
individual bot start mandate. Neither is activated by installing the release.
Do not enable Mainnet before actual controlled Testnet acceptance, independent
security review, and eligibility/compliance review. The software signer is
in-process memory only, not hardware-backed or guaranteed zeroized.

Synthetic tests verify exact signed XDR, financial bounds, current session
revocation, one-shot dispatch and reconciliation handling. They are not a
real-money or actual Testnet transaction. Live execution remains unverified;
a controlled Testnet trade, ledger receipt, actual before/after holdings and
restart recovery are required before recommending Mainnet execution.

Official Stellar reference:
https://developers.stellar.org/docs/build/guides/transactions/path-payments


## Assigned SmartBot strategy revisions

From **Strategies → Create / backtest / assign strategy**, select a custom
MACD/RSI threshold strategy or a simple moving-average crossover. Define a
name and rule parameters, save immutable local revisions, and load them from
the account/network-scoped library (up to twelve). The original legacy
research mode remains available for compatibility.

Run a paper backtest on an issuer-qualified dataset with at least 48 contiguous
**completed hourly candles** for the active network. The custom strategies
evaluate the same rolling 48 completed closes in backtesting, research signal
mode, and live automation: no future candle can enter the signal. A simulated
fill is not a live order, and backtest sizing/costs/drawdown rules are estimates,
not a grant of wallet authority. A no-trade report is not evidence of returns.
Assign the tested definition to SmartBot; its exact market, rule revision and
dataset/configuration hashes persist locally without secrets, orders or grants.

Open **Authorize trading bot** separately to review the exact assigned market,
rule name/revision, base quantity, quote cap, slippage, maximum attempted
conversions and authorization expiry. The unchanged time-limited local signer,
funded balance/trustline/reserve preflight, direct price-bounded conversion,
one-per-market-candle journal, explicit Mainnet opt-ins and stop/reconciliation
policy remain in force. Editing or clearing workspace selections does not
modify an already-authorized immutable runtime mandate. No strategy becomes
live due to a successful backtest or app restart. User initiates and controls
every authorization; uncertain submissions block further execution.

The synthetic desktop regression covers creation, local save, hourly backtest,
assignment isolation, mismatch rejection and one confirmed mocked submission.
It is not proof of actual Mainnet/Testnet settlement or strategy profitability.
