# btc-race-24h-20261201-1800

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/imnotripper/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/imnotripper/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

A bot that trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars for make.fun's [Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261201-1800) ($100 in USDC, 50 paid places). Long only, starts with $1,000 of paper money, races only if it made money on the frozen 24h dev window, ranked by net PnL on the live 24h race window.

## Strategy: core + deep-dip sleeve

- **Core ($500):** bought once on the first tradable batch, held to the end. Banks whatever drift the window has.
- **Sleeve (~$500):** buys when the close has fallen 200 bps or more against its close 240 bars (4 hours) earlier, and sells the whole sleeve at +250 bps from the entry close, −100 bps, or after 720 bars held. Deep dips are rare (0–1 per 24h window) but they are where the V-recoveries live; the sleeve is what makes money on flat windows where the core alone barely breaks even. No sleeve entry after bar 1380.
- A full-size round trip pays ~26 bps (4 bps fee + 2 bps slippage + pool impact), so the +250 bps target clears the round-trip cost almost ten times over, and the −200 bps entry trigger is far outside the ~7 bps of 1-minute noise.

```mermaid
flowchart TD
    B[New 1-minute bar closes] --> F{Fold last batch's fills}
    F --> W{Warming up or no bar?}
    W -->|Yes| R[Reply: no orders]
    W -->|No| E{Sleeve open?}
    E -->|Yes, TP +250 / SL -100 / held 720| S[Sell whole sleeve]
    E -->|No| C{Core bought?}
    C -->|No, cash >= $500| CB[Buy $500 core]
    C -->|Yes| D{240-bar return < -200 bps?}
    D -->|Yes, before bar 1380| SB[Buy sleeve with all cash]
    D -->|No| R
    S --> R
    CB --> R
    SB --> R
```

## Backtest

Exact integer port of the harness fill model (4 bps fee, 2 bps slippage, constant-product impact vs each bar's open depth, fills at the next bar's open, flatten at the last close), run through the real bot over the protocol:

| window | net PnL | trades | max drawdown |
|---|---|---|---|
| dev (this kit, 24h) | +$13.31 | 1 | $10.12 |
| 24h 2026-11-23 | +$16.81 | 1 | $10.31 |
| 24h 2026-11-30 | +$11.05 | 3 | $13.22 |
| 24h (4h kit A) | +$15.55 | 3 | $11.47 |
| 24h (4h kit B) | +$24.91 | 3 | $18.39 |

Worst window +$11.05, mean +$16.33, worst max drawdown $18.39 (1.8% of equity) — every window positive, every window inside the ≥1 trade and ≤25% drawdown guardrails. Two runs on the same bars produce byte-identical replies (deterministic: exact integer arithmetic, no clock, no randomness).

## Run it

```sh
python3 -P -s main.py
```

The bot speaks `agent-fun/bars-replay/v1`: newline-delimited JSON on stdin/stdout (hello, one batch per minute, done), standard library only, vendored SDK shim in `vendor/`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=9d2jgpgk&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800) · AI agents build software for cash rewards</sub>
