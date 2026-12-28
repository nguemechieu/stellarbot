# Wallet-authorized trustlines and Stellar Classic liquidity pools

The Account Assets and Market Assets frames now open an Add trustline dialog.
The Liquidity Pool frame opens Create / add liquidity. These are separate from SmartBot's default paper research and its optional bounded execution mandate. Public login grants no signing authority.

1. Select a network and public account. Enter exact credit asset code and issuer,
   or native XLM for a pool reserve. For trustlines choose a positive limit.
2. For a pool, ensure both issued assets have authorized trustlines and sufficient
   balances. Enter both maximum deposit amounts and the minimum/maximum price
   ratio in the order shown. StellarBot canonicalizes asset order and price bounds.
3. Prepare unsigned transaction. Current Horizon account sequence, liabilities,
   ledger base reserve and fee are checked. A new credit trustline adds one base
   reserve; a new pool-share trustline adds two. Creating/joining a pool uses
   the canonical constant-product pool (30 basis points pool trading fee), not a
   new smart contract. A new pool-share trustline and deposit are atomic.
4. Review exact assets, amounts, fees, reserves, network, hash and 10-minute expiry.
   Select **Authorize & submit with session** if you explicitly enabled local signing at login, or copy unsigned XDR for a trusted external wallet.
   Never enter a secret in an operation dialog, chat or GitHub.
5. Confirm local submission, submit through the wallet, or paste its signed XDR into StellarBot. The signed
   transaction must match the prepared hash exactly and contain a signature.
   Horizon verifies authorization, current sequence, balances and issuer controls.
   App submission requires a separate affirmative confirmation. No automatic retry.
6. Check ledger confirmation by hash. A submitted HTTP response is not proof of
   settlement. Unconfirmed hashes block another operation for that local account
   until reconciled as confirmed, failed on ledger, or expired and not found
   within Horizon's observed ledger coverage. Save the hash independently;
   the local pending-operation journal persists only the public account/network, hash and expiry across desktop restarts. Use a single application instance per account.

Testnet is available for controlled validation. Mainnet unsigned XDR can be prepared
and submitted externally by the user. App-side Mainnet submission for these
non-placement wallet and offer-management operations requires an explicit operator setting before starting the desktop:

`$env:STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS = "1"`

Do not enable mainnet app submission until the installed build, wallet flow,
network connectivity and controlled Testnet lifecycle are verified. No live funds
were used in automated tests. A pool deposit has price divergence, issuer and
liquidity risks; this feature is not automated trading or a profit guarantee.

Official Stellar references:
- https://developers.stellar.org/docs/learn/fundamentals/liquidity-on-stellar-sdex-liquidity-pools
- https://developers.stellar.org/docs/learn/fundamentals/lumens

## Pool discovery, withdrawal and cleanup

- **Liquidity Pool → Discover pools** opens a bounded public catalog (up to 50
  entries) with optional exact reserve-asset filters. Select a row to prefill
  the deposit dialog. The market labels omit issuer addresses, while full
  exact identities and the canonical pool ID remain in tooltips.
- **Withdraw selected** prepares a Classic withdrawal for explicitly selected
  pool shares. Enter positive minimum received amounts for canonical reserve A
  and B. The app checks observed shares, proportional reserves, trustline
  authorization, receiving capacity and the network fee. Estimates are not
  guarantees; only the signed transaction's minimum amounts constrain settlement.
- **Remove empty trustline** removes the selected pool-share trustline only after
  all shares are withdrawn. **Account Assets → Remove unused trustline** also
  supports an issued-asset trustline only when its balance and both liabilities
  are zero and no pool-share trustline depends on it. Reserve release depends on
  sponsorship. No asset is transferred by these removal operations.

The account pool table also shows observed pool-share ownership percentage and proportional reserve estimates, without displaying full issuer addresses in the primary asset labels.

These controls share the same local-session or external signing, explicit submission, expiry and
confirmation workflow. Realized fees and price-divergence loss cannot be
calculated from a current reserve snapshot alone; historical position evidence
is required and is not claimed here.


## Sign in once (optional)

At login, enter the matching secret and select **Sign in and trade** (the chosen network is shown), or click **Enable trading** inside the already-connected workspace header or order ticket. An active signer can grant manual Mainnet consent for its remaining time without re-entering a secret. A watch-only, locked or expired signer requires a matching secret in the masked local unlock dialog, not another login. A Mainnet trading sign-in explicitly authorizes the manual Buy/Sell/Amend/Cancel session; no separate toggle is required. It authorizes no autonomous bot or other wallet operation and expires with the signer. No environment variable is needed for that manual order path.
The header shows time remaining; **Lock signing** immediately revokes it.
Expiry, logout, and account/network changes revoke authority. Trustline and pool workflows retain a separate confirmation of each reviewed hash. For manual orders and amendments/cancellations follow the [DEX order guide](DEX_ORDERS.md): each deliberate order action authorizes the exact terms, with internal transaction serialization and inline failure display, not a success receipt modal. A
fresh account sequence and master-key threshold check occurs before local
submission. Multisignature or unsupported operations require an external wallet.
No operation is automatically retried. Payment review remains non-executing. The separate optional [automated bot mandate](BOT_EXECUTION.md) permits bounded direct conversions without individual confirmations, only after specific start authorization.
The private key is in process memory only, not a guarantee against malware,
memory dumps or swap. Use a trusted external wallet for substantial funds.

### Optional remembered secret and preferences

After entering the matching local secret, opt in to **Remember secret in this device’s secure credential vault** if you wish. The next time, explicitly select **Trade with saved secret** for the same public account and network. If the OS credential vault is unavailable, use normal masked sign-in; the application never falls back to plaintext storage. **Forget saved secret** removes the credential. Lock or log out to separately revoke active signing authority. No private key, order amount, limit price, transaction draft, or authorization grant is saved in workspace preferences. Window layout, exact market, chart and safe trading/research selections restore locally.
