# Security and incident response

This is a development release candidate, not a live trading release. Its original Login and Home workspace use public Stellar data. A masked optional key field verifies the matching public key locally, clears the input immediately, and never sends or persists the seed. That check is not proof of current on-chain signing authority. No private signing key is retained by the controller or bot, and no transaction is built or submitted.

## Historical exposure

Prior revisions tracked local wallet/settings files, configuration with credential-like values, databases, logs, compiled binaries, and exports. Removing them from a new revision does not erase Git history, forks, clones or published packages. Treat credentials ever committed or entered into affected builds as potentially compromised. Do not use the old signing account or its secret for testing.

The repository owner should independently:
- Revoke or rotate package registry, news, Telegram, OpenAI and database credentials if they were real, and check provider access history.
- Review any wallet whose seed was entered into the previous build or stored in settings/CSV. Use a trusted external wallet and appropriate account recovery/rekey procedure; never paste seeds into chat or tickets.
- Review GitHub secret-scanning alerts and arrange a separately approved history scrub if needed. History rewriting is disruptive and cannot revoke already copied credentials.
- Delete local plaintext exports or settings only after securing legitimate recovery material. Never delete financial records automatically.

No token or wallet credential is required to run the RC. Report suspected vulnerabilities privately to the repository owner; do not publish credential values.

