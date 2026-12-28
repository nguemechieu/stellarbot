# Desktop workspace

The main PySide6 window keeps the existing Stellar account and session model. Its
navigation groups the original sixteen frames under Trading, Portfolio,
Automation, Research and Activity; Paper Research, Soroban Studio and Settings
are also directly accessible. No trading logic is replaced.

| Shortcut | Opens or performs |
| --- | --- |
| Ctrl+1 | DEX terminal |
| Ctrl+2 | Account assets |
| Ctrl+3 | Automation dashboard |
| Ctrl+4 | Paper research |
| Ctrl+5 | Soroban Studio |
| Ctrl+6 | Settings |
| Ctrl+L | Focus workspace navigation |
| Ctrl+R | Refresh public observations |

The top bar identifies the connected account and network, shows current local
signing authorization, and displays the state of the most recent account
observation. The native XLM balance is **not** a portfolio valuation or spendable
amount. No value is invented for missing/failed account reads. The tooltip
identifies the observation, while offline fixtures explicitly show no live
connection. Stop bot calls the existing cooperative stop controller; it is not
a cancellation or reversal of transactions submitted before the stop request.

Select Dark or Light in Settings. Appearance and normal window placement are
stored locally as validated presentation settings; account workspace settings
remain scoped to exact wallet and network. Placement is clamped to the available
screen bounds, including monitors with negative coordinates, and a removed
monitor's window is recentered on a visible screen. Chart canvases may retain
their contrast colors. No private keys, signing grants, trade quantities or
order prices are stored in appearance preferences.

Automated tests cover geometry recovery, theme preference, exact navigation,
observation-state updates and the real stop path through the normal Home frame.
Physical monitor, accessibility-device and native compositor acceptance
remain separate.
