# Execution monitor

Open **Activity → Transactions → Execution monitor** (also available in Active Offers) to check an outstanding
reviewed Stellar Classic transaction on its exact network and source account.
The existing wallet-operation journal stays authoritative. Copying unsigned XDR
is recorded as exported, not submitted; explicitly clicking Submit and
confirming it is recorded as a submission request, not as settlement. In the RC3
candidate direct local Buy/Sell, a deliberate Place click replaces a separate
review confirmation; only the internally verified order may be dispatched.

The monitor performs read-only, bounded Horizon queries every twelve seconds
while the dialog is open and an unresolved hash exists. Pause or close it
without sending or replaying a transaction. It verifies the selected network,
exact transaction hash, source account, successful flag, ledger number and
reviewed expiry; fee and operation count are shown only when present. A 404
before the reviewed expiry is awaiting ledger evidence, not a failure. The
existing retention-aware expiry reconciliation is used after expiry. The hash is
queried again after confirming retained ledger coverage beyond the expiry. This
prevents a stale 404 from clearing the journal when Horizon catches up; if a
receipt appears or the follow-up lookup fails, the next read-only observation
must resolve the outstanding transaction.
Mandatory read-only account/network/ledger observations may retry a transport
failure once within the existing 25-second observation budget. Rate limits,
TLS failures, malformed responses, exact-hash lookups and submitted envelopes
are not retried by this policy.
Provider failure, mismatched identity, malformed response or uncertain absence
never unlocks the pending journal. The exact terminal observation is synced
locally before the pending hash is released, and a terminal reviewed hash
cannot be replayed through the app. Pending-journal writes are serialized across concurrent desktop instances with a lock; an unavailable or busy lock fails closed.

The local history shows the latest observations scoped to the connected
network and public address. It contains only public hashes, expiry, operation
category, intent, ledger evidence, and observation timestamps. It does not
retain unsigned or signed XDR, seeds or private keys. Local history is not
cryptographic attestation or independent custody proof.

**Important:** confirmed on ledger does not mean a DEX offer was fully filled
or a payment was independently settled. Reconcile the existing Offers, Trade
History, Payments and account views for those facts. This monitor does not
enable live automatic bot trading, and it does not initiate a financial action.

Provider contract: [Horizon retrieve a transaction](https://developers.stellar.org/docs/data/apis/horizon/api-reference/retrieve-a-transaction)
and [transaction object](https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/transactions/object).

Verification: a bounded Mainnet public historical-transaction probe at ledger 66234496 returned an exact-source confirmed observation with one operation and a fee of 10,113 stroops. This was a read-only parser test against public data, not a transaction prepared or executed by StellarBot.
