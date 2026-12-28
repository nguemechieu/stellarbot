# Trading and signing

[Documentation home](Home.md)

## Distinguish the execution modes

| Mode | Authority | Current release boundary |
| --- | --- | --- |
| Public account / market viewing | Public address only | Read-only; no wallet authority |
| Paper research | Local complete candle dataset | Simulation, no order submission |
| Manual Classic DEX buy/sell | Explicit local signing session or version-specific supported external wallet workflow | Exact issuer-qualified funded limit offers; ledger receipt not fill proof |
| Classic wallet / offer-management operations | Separate review, explicit submission | Trustlines, supported liquidity pool and offer operations only |
| Automated Classic spot conversions | Separate bounded mandate plus active local signer | Testnet validation pending; Mainnet explicitly disabled by default |

## Optional short-lived signer

At login, entering the matching secret and selecting **Sign in and trade** authorizes a scoped software signer in process memory for that network/account. You can instead select **Enable trading** in an already-connected header or order ticket. An active matching signer needs only manual consent (no secret re-entry or time extension); a watch-only or locked/expired session needs the matching secret in the masked local dialog. Authorization never changes the connected wallet or market. A public-address-only sign-in does not authorize signing. The private key is not stored in settings or sent to the provider. This is not hardware-backed storage or guaranteed memory erasure; malware, swap and crash dumps can expose process state. Keep wallet administration outside the app, and use a trusted independent wallet for substantial funds.

- Keep Testnet and Mainnet separate. Never test with customer or production assets.
- Lock signing, logout, expiry and account/network changes revoke new signing and stop bot execution.
- Already transmitted transactions and existing resting limit offers can still settle or fill after revocation. Reconcile them independently.
- Never upload or paste secrets into a review screen, ticket, GitHub, or support chat.

## Order placement

See the [DEX orders guide](../DEX_ORDERS.md) for behavior on the installed release. The RC8 candidate supports Market/Limit selection: choose the exact pair, side and order type. Limit accepts manual or current-book price; Market requires a fresh book quote, amount and explicit price bounds. Click **Place market/limit Buy/Sell**. The click authorizes only those terms, with internal envelope construction, signing and checks. No raw XDR entry, second confirmation or successful receipt popup is shown in this flow. The order button indicates progress; errors and unresolved outcomes display inline, and the Execution Monitor retains detailed evidence. Manual amendments and cancellations use the same session. This does not waive explicit Mainnet consent, guarantee a fill or make unsupported multisignature operations locally executable. Non-order wallet operations retain their separate review controls.

A ledger success can mean a limit offer was placed, partially filled, or fully filled; verify Active Offers, Trade History and account balances. Never repeat an uncertain submission to force execution.

## Bot mandate

Use the separate **Authorize trading bot** dialog when intentionally testing the bot. Select one exact issuer-qualified market, fixed base amount, maximum quote per conversion, 1–100 bps spread/slippage, 1–5 attempts and a duration within the current signing session. The bot may act within the mandate without confirmation on each order. It uses bounded direct Classic self-conversions, not persistent resting offers, shorting or leverage. Stop or lock signing to prevent new sends.

Manual Mainnet Buy/Sell is authorized by the labeled Mainnet trading sign-in or explicit in-workspace fallback; the session-only choice is never saved, and the exact Place click is still required. Other Mainnet wallet operations retain the owner setting `STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS=1`; Mainnet bot requires that plus `STELLARBOT_ENABLE_MAINNET_BOT=1`. Both environment flags remain off by default. They are release launch controls, not customer credentials or substitutes for security, compliance, eligibility and explicit wallet authorization. Do not enable them until the controlled Testnet lifecycle and independent security gates pass.

See [Bot execution](../BOT_EXECUTION.md), [Execution monitor](../EXECUTION_MONITOR.md), [Wallet operations](../WALLET_OPERATIONS.md) and [Security](../../SECURITY.md).

### Optional remembered secret and preferences

After entering the matching local secret, opt in to **Remember secret in this device’s secure credential vault** if you wish. The next time, explicitly select **Trade with saved secret** for the same public account and network. If the OS credential vault is unavailable, use normal masked sign-in; the application never falls back to plaintext storage. **Forget saved secret** removes the credential. Lock or log out to separately revoke active signing authority. No private key, order amount, limit price, transaction draft, or authorization grant is saved in workspace preferences. Window layout, exact market, chart and safe trading/research selections restore locally.
