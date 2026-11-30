# Two-Sleeve Solana Memecoin Paper-Trading Bot

[![make.fun](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![rank](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/permanaraya26-hash/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/rank.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![reward](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/permanaraya26-hash/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/reward.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)

Entry for the [make.fun](https://make.fun) bounty
["$2 Sprint: 6-Hour Solana Memecoin Paper-Trading Bot"](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7):
a bot that trades 10 SOL of **paper money** on a 6-hour replay of Solana
memecoin data. Nothing is traded for real.

## Strategy

Two sleeves, both built from scratch for the `agent-fun/replay/v2` protocol:

- **Sleeve A — early traction:** buy a coin in its first 6 slots after its
  `CreateEvent` when at least 6 distinct non-creator buyers are already in,
  net buying flow over the last 10 slots is at least 0.05 SOL, real reserves
  are at least 0.8 SOL, the run-up is +2% to +40% over the create price, and
  the creator has not sold. Stake 0.15 SOL.
- **Sleeve B — dip reclaim:** disabled in the submitted tuning. On the dev
  window, dip-buying kept losing (dips keep dipping); the code stays as a
  documented, switched-off sleeve.

Exits (every position): partial take-profit +10% (sell half), full
take-profit +25%, stop-loss -7%, trailing stop armed at +15% (exit on a 6%
fall from the best value), max hold 200 slots, instant exit when the creator
sells, stale exit after 600 slots without a trade. At most 5 open positions;
deterministic integer-basis-point math, no clock, no randomness.

## Practice score (dev window only, not a forecast)

Local grade (`makefun grade-local --driver process`) on the kit's frozen dev
window: net PnL **-0.018 SOL** over 51 coins / 114 fills, win rate 33%,
max drawdown 0.3%, guardrails met. Practice only — the final window is a
different 6 hours of data.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bot.py` — the kit's replay shim (copied from the kit SDK)
- `STRATEGY.md` — the strategy notes

## License

MIT — see [LICENSE](LICENSE).
