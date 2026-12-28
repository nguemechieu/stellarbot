# Security and incident response

This is a development release candidate, not a live trading release. Public login is read-only. A masked optional key field checks the matching public key locally; the input is cleared immediately and the seed is never sent to the provider or written to application settings. Optional device-local storage is explicitly opt-in and uses only a supported operating-system credential vault. If the user explicitly opts in, a matching keypair is retained only by a desktop session signer, for at most 15 minutes. Logout, Lock signing, account/network change and expiry revoke it. The research engine remains public-key only. An explicitly authorized automated conversion executor may use the separate scoped session signer; the bot does not receive a raw key.

Manual Classic Market/Limit Buy/Sell and exact account-owned offer changes require an exact issuer-qualified pair, quantity,
fixed limit or fresh explicit market bound and explicit Place click within a matching active local signing
session. The app prepares and signs internally, with no second confirmation
or raw XDR in that flow. The worker records journal and ledger evidence even if the originating panel is closed; successful results refresh account activity and only errors or uncertain status are shown inline. Other supported manual wallet operations retain
separate review and confirmation. The signer checks source, network, hash,
operation allowlist and expiry; a fresh Horizon preflight checks account
sequence and master-key threshold before submission. The shared journal
atomically reserves a pending direct order, refusing even a duplicate hash.
An expired/replaced signing session blocks dispatch. Mainnet manual Buy/Sell/Amend/Cancel requires a clearly labeled trading sign-in using the matching local key, or explicit in-workspace fallback consent (legacy application opt-in remains compatible). No second sign-in or per-order consent screen is required. In-workspace authorization reuses an active matching signer without extending expiry. A new masked-key unlock is allowed when no signer is active. Scope and authorization epoch are rechecked before granting; logout, lock, account switch or signer replacement during the prompt prevents authority from being granted. No signing grant or timeout is persisted, and authorizing a session does not submit any transaction. The trading consent permits only exact Market/Limit placement and account-owned offer changes; other wallet operations and bots retain their separate application flags. The dispatch boundary independently validates the exact intent, signature, fresh sequence, signing authority and current session before the single POST. Unsupported/multisignature orders cannot use direct local
placement. A resting limit offer may fill after the session ends; it is not
new signing authority. A separately approved, short-lived automated mandate
permits direct, price-bounded self-conversions only; the pending journal blocks
unsettled transactions and duplicate candle execution. Default research mode
never signs. Mainnet automated operation requires both independent flags and
remains unverified.

This is software signing in process memory, not hardware-backed storage or guaranteed memory zeroization. A compromised computer, debugger, malware, crash dump or swap may expose memory. Prefer an external hardware or trusted wallet for significant funds. Never use a previously exposed seed. No live transactions have been performed by these tests.

## Historical exposure

Prior revisions tracked local wallet/settings files, configuration with credential-like values, databases, logs, compiled binaries, and exports. Removing them from a new revision does not erase Git history, forks, clones or published packages. Treat credentials ever committed or entered into affected builds as potentially compromised. Do not use the old signing account or its secret for testing.

The repository owner should independently:
- Revoke or rotate package registry, news, Telegram, OpenAI and database credentials if they were real, and check provider access history.
- Review any wallet whose seed was entered into the previous build or stored in settings/CSV. Use a trusted external wallet and appropriate account recovery/rekey procedure; never paste seeds into chat or tickets.
- Review GitHub secret-scanning alerts and arrange a separately approved history scrub if needed. History rewriting is disruptive and cannot revoke already copied credentials.
- Delete local plaintext exports or settings only after securing legitimate recovery material. Never delete financial records automatically.

No token or wallet credential is required to run the RC. Report suspected vulnerabilities privately to the repository owner; do not publish credential values.


## CodeQL alert #20: public network identity

The alert's reported 24-step data flow originates in a test fixture at
`test/test_market_intelligence.py:76`, from the SDK's public Testnet network
identifier (the protocol uses the name "network passphrase"). It is not a
password, wallet seed, API key, or authentication credential. SHA-256 is used
to fingerprint public market/ledger evidence bytes, not to store passwords.
The public reader now restricts endpoints and rejects unexpected
credential-like fields before recording fingerprints. The network identity
response is checked by equality and no longer hashed; only validation status
and response size are recorded. Evidence fingerprints on market records are
unchanged. Do not use this fingerprint routine to derive or store secrets.
The CodeQL alert is a false positive for password hashing; confirm its
resolution on the exact release scan and retain this audit explanation.

## Optional local credential storage

Only explicit successful local trading sign-in with the remember option can save a matching wallet secret. The operating-system credential vault (Windows Credential Manager, macOS Keychain or Linux Secret Service) is scoped by exact public address and network. No generic keyring plugin or insecure fallback is accepted. Each later use requires a deliberate saved-secret sign-in; the 15-minute signer, lock/logout/expiry, separate bot policy and transaction reconciliation are unchanged. Forget removes the saved credential, not an active in-memory session. The OS account and device remain the trust boundary; this does not promise hardware-backed isolation or protect against a compromised OS. Physical-device vault acceptance remains required.
