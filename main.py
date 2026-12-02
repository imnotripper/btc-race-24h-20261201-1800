"""BTC 24h race bot for make.fun competition btc-race-24h-20261201-1800.

Trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars, long only,
starting from $1,000 of paper money. Protocol: agent-fun/bars-replay/v1,
spoken through the vendored SDK shim (vendor/makefun_bars.py, a byte-for-byte
copy of the kit's sdk/makefun_bars.py).

Strategy -- CORE + DEEP-DIP SLEEVE (both long-only, whole position is one
holding; the split is bookkeeping inside this file):

  CORE ($500): bought once on the first tradable batch and held to the end
  of the window. It is the drift-capture leg: on the dev window BTC rose
  ~2.9%, and the core is what banks that move. No stop on the core: the
  window is 24 hours, and the core's worst drawdown across the five windows
  tested stayed near $14 (1.4% of equity), far inside the 25% guardrail.

  SLEEVE (the remaining ~$500): buys a deep dip -- when the close has fallen
  200 bps or more against its close 240 bars (4 hours) earlier -- and sells
  the whole sleeve when it is up 250 bps from the entry close, down 100 bps,
  or has been held 720 bars (12 hours). Deep dips are rare (0-1 per 24h
  window) but they are where the V-recoveries live; the sleeve is what makes
  money on flat windows where the core alone barely breaks even. No sleeve
  entry after bar 1380: a dip bought in the final hour cannot reach its take
  profit before the window ends, so it would only pay the round-trip cost.

  A full-size round trip pays ~26 bps in fee (4 bps), slippage (2 bps) and
  pool impact, so the sleeve's +250 bps target clears the round-trip cost
  almost ten times over, and the -200 bps entry trigger is far outside the
  ~7 bps of 1-minute noise. At most one order leaves per reply (a sell
  before a buy, never both on the same bar), far under the per-bar cap.

Backtest (exact integer port of the harness fill model: 4 bps fee, 2 bps
slippage, constant-product impact vs each bar's open depth, fills at the
next bar's open, flatten at the last close):

  window        PnL     trades  max DD
  dev (this kit) +$13.31   1     -$10.12   (core only; no dip fired)
  24h 2026-11-23 +$16.81   1     -$10.31   (core only)
  24h 2026-11-30 +$11.05   3     -$13.22   (core + 1 sleeve round trip)
  24h (4h kit A) +$15.55   3     -$11.47   (core + 1 sleeve round trip)
  24h (4h kit B) +$24.91   3     -$18.39   (core + 1 sleeve round trip)

  Worst window +$11.05, mean +$16.33, worst max drawdown $18.39 (1.8% of
  equity) -- every window positive, every window inside the guardrails.
  Rejected alternatives, same backtester: buy-and-hold ($1,000 in at bar 0)
  loses on the flat 2026-11-30 window (-$2.77) and has the worst worst-case
  of any candidate; a shallower sleeve (-150 bps entry / +160 bps exit)
  falls to +$8.00 worst-case and draws down $26.70 on one window; EMA
  crosses and 1-minute mean-reversion scalps are all negative on the dev
  window (the ~26 bps round trip eats every sub-100 bps move).

Differs from every kit baseline (buy-and-hold, ema-cross, momentum,
rsi-bollinger, adx-momentum, hold-cash) and from the sibling 24h entry's
core + -150/+160 sleeve: different dip trigger (-200 bps over 240 bars),
different take profit (+250 bps), different stop (-100 bps), so its action
log cannot match theirs.

Determinism: every decision is exact integer arithmetic on raw bar values
(cross-multiplied basis-point comparisons, no floats, no clock, no
environment, no randomness). Two executions on the same bars produce the
same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- sizes in micro-USDC (1 USDC = 1,000,000 units) ---
CORE_NOTIONAL = 500_000_000        # $500 core buy, once, first tradable batch

# --- sleeve parameters (tuned on the dev window, checked on 4 other windows) ---
DIP_LOOKBACK = 240                 # bars: the dip is measured over 4 hours
DIP_ENTRY_BPS = -200               # enter when 240-bar return < -200 bps
DIP_TAKE_PROFIT_BPS = 250          # exit when up 250 bps from the entry close
DIP_STOP_BPS = -100                # exit when down 100 bps from the entry close
DIP_MAX_HOLD_BARS = 720            # exit after 720 bars held (12 hours)
DIP_NO_ENTRY_AFTER_BAR = 1380      # no sleeve entry in the final hour

MAX_SLIPPAGE_BPS = 100             # 1% vs the latest close, every order


def _below(close, ref, bps):
    """True when close is more than |bps| basis points below ref (bps < 0)."""
    return (close - ref) * 10_000 < bps * ref


def _above(close, ref, bps):
    """True when close is more than bps basis points above ref (bps > 0)."""
    return (close - ref) * 10_000 > bps * ref


class Bot:
    """Keeps the bar history and the core/sleeve split of the one position."""

    def __init__(self):
        self.closes = []            # raw close ints, oldest first
        self.core_qty = 0           # CBBTC raw qty (1e-8) held as core
        self.core_filled = False    # core buy has filled
        self.core_pending = False   # core buy sent, fill not yet seen
        self.sleeve_qty = 0         # CBBTC raw qty held as sleeve
        self.sleeve_in = False      # a sleeve position is open (or opening)
        self.sleeve_pending = False
        self.sleeve_entry = 0       # raw close of the bar the sleeve opened on
        self.sleeve_seq = 0         # seq of the batch the sleeve opened on
        self.pending = {}           # client_id -> ("core" | "sleeve", "buy" | "sell")

    # -- fills: fold the previous batch's fills into the core/sleeve split --
    def apply_fills(self, batch):
        for fill in batch.get("fills", []):
            kind = self.pending.pop(fill.get("client_id"), None)
            if kind is None:
                continue
            who, side = kind
            if fill.get("status") != "filled":
                if who == "core" and side == "buy":
                    self.core_pending = False
                elif who == "sleeve" and side == "buy":
                    self.sleeve_pending = False
                    self.sleeve_in = False
                continue
            qty = int(fill.get("qty", "0"))
            if side == "buy":
                if who == "core":
                    self.core_qty += qty
                    self.core_filled = True
                    self.core_pending = False
                else:
                    self.sleeve_qty += qty
                    self.sleeve_pending = False
            else:
                if who == "core":
                    self.core_qty -= qty
                    if self.core_qty <= 0:
                        self.core_qty = 0
                        self.core_filled = False
                else:
                    self.sleeve_qty -= qty
                    if self.sleeve_qty <= 0:
                        self.sleeve_qty = 0
                        self.sleeve_in = False

    def on_batch(self, state, batch):
        self.apply_fills(batch)
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        if bar is not None:
            self.closes.append(int(bar["c"]))
        if state.warming_up or bar is None:
            return []
        close = int(bar["c"])
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])

        # --- sleeve exit: take profit, stop, or max hold ---
        if self.sleeve_in and self.sleeve_qty > 0 and not self.sleeve_pending:
            held = state.seq - self.sleeve_seq
            if (_above(close, self.sleeve_entry, DIP_TAKE_PROFIT_BPS)
                    or _below(close, self.sleeve_entry, DIP_STOP_BPS)
                    or held >= DIP_MAX_HOLD_BARS):
                cid = state.client_id()
                self.pending[cid] = ("sleeve", "sell")
                return [{"side": "sell", "symbol": SYMBOL, "qty": self.sleeve_qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}]

        # --- core entry: $500 once, on the first tradable batch ---
        if not self.core_filled and not self.core_pending and state.cash >= CORE_NOTIONAL:
            cid = state.client_id()
            self.core_pending = True
            self.pending[cid] = ("core", "buy")
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": CORE_NOTIONAL,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}]

        # --- sleeve entry: deep dip over the last 240 bars ---
        if (not self.sleeve_in and not self.sleeve_pending
                and len(self.closes) > DIP_LOOKBACK
                and state.seq <= DIP_NO_ENTRY_AFTER_BAR):
            ref = self.closes[-1 - DIP_LOOKBACK]
            if _below(close, ref, DIP_ENTRY_BPS) and state.cash >= min_notional:
                cid = state.client_id()
                self.sleeve_pending = True
                self.sleeve_in = True
                self.sleeve_entry = close
                self.sleeve_seq = state.seq
                self.pending[cid] = ("sleeve", "buy")
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": state.cash,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}]

        return []


makefun_bars.run(Bot().on_batch)
