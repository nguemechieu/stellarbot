# Market news providers

The original Forex News frame now displays headline links from multiple real providers.
No account address, secret seed, balances, trades or strategy details are sent to any provider.

| Provider | Default | Coverage |
| --- | --- | --- |
| CoinDesk | Enabled, no key | Broad crypto news (headline links only) |
| Federal Reserve | Enabled, no key | Official monetary-policy press releases |
| ECB | Enabled, no key | Official press releases, speeches and interviews |
| NewsData.io | Enabled if key configured | Searchable Stellar/XLM/Soroban headlines |

Sources: [CoinDesk RSS](https://www.coindesk.com/coindesk-news/2021/09/17/coindesk-rss),
[Federal Reserve RSS](https://www.federalreserve.gov/feeds/feeds.htm),
[ECB RSS](https://www.ecb.europa.eu/home/html/rss.en.html),
[NewsData API key](https://newsdata.io/documentation/get-api-key).
Provider availability and content delays depend on the publisher and subscription.
Check applicable feed and API licensing before redistribution.

## Local configuration (PowerShell)

Set only the values you need before starting StellarBot:

```powershell
$env:STELLARBOT_NEWS_PROVIDERS = 'coindesk,fed,ecb,newsdata'
$env:STELLARBOT_NEWSDATA_API_KEY = '<your own API key>'
$env:STELLARBOT_NEWSDATA_QUERY = 'Stellar OR XLM OR Soroban'
stellarbot
```

The key is optional for public RSS; never put it into source code, Git, screenshots or logs.
It is sent only in the HTTPS X-ACCESS-KEY header to NewsData.io. Disable a provider by
removing its ID from the comma-separated setting. An empty setting disables all providers.
The UI shows each provider's status independently; errors never become fabricated headlines.
NewsData plans can delay articles. The displayed publication time is separate from refresh time.
Failed providers retain only their in-session previously observed headlines, marked Cached.
Refresh runs in the background every 20 minutes with a one-minute manual cooldown.
Double-click a headline to open its HTTPS publisher link.
