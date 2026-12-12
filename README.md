# Dead Coin Pulse

Finds Solana memecoins that were dead for weeks and suddenly trade again, and turns each one into a shareable card. On X: [@DeadCoinPulse](https://x.com/DeadCoinPulse). dead coins. live pulse.

A GitHub Action scans the Solana trending pools on GeckoTerminal every 3 hours, classifies every coin and publishes the feed to GitHub Pages. No API key, no server, no paid service.

## Statuses

| Status | Rule |
|---|---|
| Resurrected | At least 30 days old and dead for at least 14 days (under $1K volume a day; single blips inside a quiet week are ignored via a 7-day median). Now at least $10K in 24h, 10x its normal, with at least $5K liquidity. |
| Comeback | Old and weak, but not dead long enough (or never under $1K a day). Now at least $50K in 24h, 20x its normal. |
| It's twitching | Dead before, some trading again, but not enough volume or liquidity to count. |
| Alive / Coma / Buried / New | Everything else. Coins younger than 30 days are always New, so copies and relaunches never count as resurrections. |

All thresholds live in `classify.py` (`Params`). The browser check on the site runs the same logic, ported to `web/tracker.js`; `test_parity.py` checks both give identical results.

## Limits

- Free daily candles reach back about six months per pool. A dead period that reaches the start of the known history is shown with a plus ("177+ days").
- Daily history comes from up to 3 pools per coin. If older pools were not loaded, the card says "dead period not fully verified".
- Coins that pump because of a real death or tragedy are removed by hand (`muted.json`).

Data: [GeckoTerminal](https://www.geckoterminal.com). Not financial advice.
