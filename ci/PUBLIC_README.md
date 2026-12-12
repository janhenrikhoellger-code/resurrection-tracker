# Resurrection Tracker

Finds Solana memecoins that were dead for weeks and suddenly trade again, and turns each one into a shareable card.

A GitHub Action scans the Solana trending pools on GeckoTerminal every 3 hours, classifies every coin and publishes the feed to GitHub Pages. `data/feed/` holds the coins caught in the last 14 days, `data/log.jsonl` every detection so far.

## Statuses

| Status | Rule |
|---|---|
| Resurrected | At least 30 days old and dead for at least 14 days (under $1K volume a day; single blips inside a quiet week are ignored via a 7-day median). Now at least $10K in 24h, 10x its normal, with at least $5K liquidity. |
| Comeback | Old and weak, but not dead long enough (or never under $1K a day). Now at least $50K in 24h, 20x its normal. |
| It's twitching | Dead before, some trading again, but not enough volume or liquidity to count. |
| Alive / Coma / Buried / New | Everything else. Coins younger than 30 days are always New, so copies and relaunches never count as resurrections. |

The coin check on the site runs the same classification in your browser; the logic is in the page source.

## Limits

- Free daily candles reach back about six months per pool. A dead period that reaches the start of the known history is shown with a plus ("177+ days").
- Daily history comes from up to 3 pools per coin. If older pools were not loaded, the card says "dead period not fully verified".
- Coins that pump because of a real death or tragedy are removed by hand.

Data: [GeckoTerminal](https://www.geckoterminal.com). Not financial advice.
