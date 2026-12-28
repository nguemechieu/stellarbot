# Release and distribution

[Documentation home](Home.md)

## Intended official download channel

TradeAdviser.org is the intended public distribution hub for StellarBot, alongside ZONES and TelegramSignalTrader. StellarBot's source repository, reviews, CI and release evidence remain independent; a download catalog entry is not a trading authorization or a claim of production readiness. Do not show the candidate as stable or expose unpublished artifact URLs as official installs.

A reviewed catalog entry should contain:

- Product and immutable release/version identifier, release channel and exact source commit.
- Supported platform and architecture, package type (wheel/source archive versus native installer), file name, size, SHA-256, and signature status if applicable.
- Official versioned artifact URL, release notes, documentation and security page.
- Availability only after an owner-approved public release is published. Archive or withdraw compromised/superseded downloads without rewriting their evidence.

The existing Python wheel and source distribution are not standalone installers. Do not claim native executable installers, code signing, or macOS support until those exact artifacts have been built and verified. Use a real public versioned download location; temporary GitHub Actions artifact URLs may expire or require authentication. Download copies must match the approved release manifest byte-for-byte.

## Maintainer checklist

1. Feature branches target `dev`, never push unreviewed changes to `master`. Review exact commit and all supported OS/Python matrix jobs, dependency audit, Docker smoke and both coverage gates.
2. Verify CodeQL and any findings; do not suppress actionable security alerts. Review credentials incident response and rotation.
3. After authorized promotion, run [Verify Windows and Linux release candidates (no publish)](https://github.com/nguemechieu/stellarbot/actions/workflows/python-publish.yml) on that exact commit. It builds the wheel/source archives, verifies clean install and emits commit-bound size/SHA-256 manifests.
4. Inspect manifests, run physical Windows/Linux QA, and complete a controlled Testnet lifecycle (signed authorization, order/conversion, receipt, actual holdings and restart recovery). Synthetic tests and read-only Mainnet checks are not this evidence.
5. Require independent security and applicable compliance/eligibility acceptance and owner approval before public financial functionality. Keep Mainnet flags off until those decisions. No stable-live readiness claim from CI alone.
6. Promote an approved immutable versioned artifact through the repository release and register only its verified public URL/checksum at TradeAdviser. Verify catalog availability and download checksum from a clean user session; publish release notes and rollback/withdrawal instructions.

Do not merge, publish a tag/package, deploy, trade or activate Mainnet as part of a candidate documentation or verification PR. See [release readiness](../RELEASE_READINESS.md) and [security](../../SECURITY.md).
