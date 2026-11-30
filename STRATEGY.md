# Strategy notes

Paper trading only: 10 SOL of paper money on a 6-hour pump.fun replay.
Rank key: net PnL in SOL, must beat holding cash (> 0 after every fee).
Guardrails: at least 20 distinct mints with >= 0.01 SOL round trips each,
max drawdown <= 50%.

## What the leaderboard taught us

Prior pump.fun replay sprint (resolved 28 Nov 2026, 2,738 entries): the winner
made 7.08 SOL with an early-traction / momentum bot; 2nd and 3rd (5.85 and
4.05 SOL) ran two-sleeve designs with winner-scaling; "Selective Momentum",
"Smooth-grind" and "early-traction sniper" filled the rest of the top 10.
Independent simulation research (2,195 pump.fun paper trades) found naive
momentum, dip-buying and migration-chasing all net-negative after fees — the
only gross edge (buy right after migration, +7.8%) was eaten by ~14pp
round-trip costs. Lesson: fees dominate, so be selective, size so the fixed
tx fee is trivial, and exit fast.

## Design

- Sleeve A (early traction, the only active sleeve): strict filters —
  >= 6 distinct buyers, >= 0.05 SOL net flow in 10 slots, >= 0.8 SOL real
  reserves, +2%..+40% run-up, creator not selling, creator buy <= 2.5 SOL.
- Sleeve B (dip reclaim): built, then disabled — on the dev window it lost
  money, consistent with the research above.
- Exits: +10% partial (half), +25% full TP, -7% SL, trailing stop (+15% arm,
  -6% from best), 200-slot max hold, exit on creator sell, 600-slot stale exit.
- Deterministic: integer bps math, coins in first-seen order, no clock/random.

## Local grades (dev window, practice only)

- v1 (loose filters, both sleeves): -0.891 SOL, 289 coins, win rate 25%.
- v2 (tight sleeve A only, TP +20% / SL -7%): -0.016 SOL, 51 coins, win 33%.
- v3 (looser entries): -0.150 SOL, 114 coins, win rate 26% — worse.
- v4 (v2 filters, TP +25%): -0.018 SOL, 51 coins, win rate 33% — submitted.
  Stress test (10 rebuilt copies) run separately; see NOTES.md.
