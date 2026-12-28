# StellarBot documentation

StellarBot is a Python desktop workstation for the Stellar network. It combines public account monitoring, exact-issuer market data, DEX charts and research with narrowly scoped, explicitly authorized wallet operations. Development candidates are not independently verified production trading releases.

## Start here

- [Getting started](Getting-Started.md): install a reviewed package and launch the app.
- [Trading and signing](Trading-and-Signing.md): wallet authority, order placement, bot mandate, settlement and safe shutdown.
- [Troubleshooting](Troubleshooting.md): stale data, missing balances, pending orders, startup problems and reporting.
- [Release and distribution](Release-and-Distribution.md): build gates, manifests and intended TradeAdviser download distribution.

## In-depth guides

| Topic | Guide |
| --- | --- |
| Architecture and execution boundaries | [Architecture](../ARCHITECTURE.md) |
| Exact markets, charts, depth and order history | [DEX workstation](../DEX_WORKSTATION.md), [DEX orders](../DEX_ORDERS.md) |
| Wallet trustlines and liquidity | [Wallet operations](../WALLET_OPERATIONS.md), [Liquidity analytics](../LIQUIDITY_ANALYTICS.md) |
| Paper research and verified datasets | [Research](../RESEARCH.md), [Market data](../MARKET_DATA.md), [Dataset manager](../DATASET_MANAGER.md) |
| Indicators and market context | [Market intelligence](../market-intelligence.md), [Watchlist](../MARKET_WATCHLIST.md), [Alerts and streaming](../MARKET_ALERTS_STREAMING.md), [News providers](../NEWS_PROVIDERS.md) |
| Portfolio risk | [Portfolio risk](../PORTFOLIO_RISK.md) |
| Bounded bot execution | [Bot execution](../BOT_EXECUTION.md) |
| Settlement and recovery | [Execution monitor](../EXECUTION_MONITOR.md), [Security](../../SECURITY.md) |
| Release evidence | [Release readiness](../RELEASE_READINESS.md), [Project CI](https://github.com/nguemechieu/stellarbot/actions) |

The existing application and account data are preserved. For bug reports use [GitHub Issues](https://github.com/nguemechieu/stellarbot/issues); suspected vulnerabilities require a private report and must never contain a seed or private credential.
