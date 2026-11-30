"""Two-sleeve pump.fun paper-trading bot for agent-fun/replay/v2.

Paper trading only: no real money, no real SOL, no on-chain transaction.
The bot reads one hello message, then one batch of market events per slot,
and answers each batch with its orders (buys and sells, at most 16 per batch).

Sleeve A — early traction: buy a coin in its first slots after its CreateEvent
when real buyers are already piling in (breadth, positive recent flow, a modest
run-up, creator not selling). Sleeve B — dip reclaim: buy a coin that ran up,
fell back from its peak, then reclaimed part of the fall with fresh buying.
Both sleeves exit fast: partial take-profit, full take-profit, stop-loss, a
trailing stop once ahead, a max hold, an instant exit when the creator sells,
and a stale exit when trading dries up.

Deterministic: no clock, no environment, no unseeded random. Coins are visited
in first-seen order and all comparisons are integer basis points, so two runs
on the same replay produce the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

BPS = 10_000
SOL = 1_000_000_000

# --- tuning knobs (all lamports / slots / bps) --------------------------------
STAKE_A = 150_000_000       # 0.15 SOL per early-traction buy
STAKE_B = 100_000_000       # 0.10 SOL per dip-reclaim buy
MIN_BUY = 10_000_000        # 0.01 SOL: the guardrail's minimum round trip
MAX_AGE_A = 6               # sleeve A only buys this many slots after create
MIN_REAL_A = 800_000_000    # sleeve A needs >= 0.8 SOL real reserves
MIN_BUYERS_A = 6            # distinct non-creator buyers before a sleeve A buy
MIN_FLOW_A = 50_000_000     # sleeve A needs >= 0.05 SOL net buying in the window
MAX_DEV_BUY = 2_500_000_000  # creator's own create-slot buy must be <= 2.5 SOL
RUNUP_MIN_A = 200           # +2% over the create price
RUNUP_MAX_A = 4000          # +40% over the create price
FLOW_WINDOW = 10            # slots of recent tape for the flow check
ENABLE_B = False            # sleeve B (dip reclaim) disabled: dips keep dipping
MAX_AGE_B = 1500            # sleeve B only buys coins younger than this
MIN_TRADES_B = 5
MIN_BUYERS_B = 6
DIP_MIN_BPS = 1200          # sleeve B: price fell >= 12% from its peak
RECLAIM_MIN_BPS = 500       # ...then recovered >= 5% off its trough
BUY_SLIPPAGE_BPS = 1000
SELL_SLIPPAGE_BPS = 10_000
TP_PARTIAL_BPS = 1000       # +10%: sell half
TP_PARTIAL_FRAC = 5000      # half of the position (bps)
TP_FULL_BPS = 2500          # +20%: sell everything
SL_BPS = 700                # -7%: sell everything
TRAIL_ARM_BPS = 1500        # +15%: arm the trailing stop
TRAIL_BPS = 600             # exit on a 6% fall from the best value
MAX_HOLD_SLOTS = 200
STALE_SLOTS = 600
CURVE_FEE_BPS = 125         # protocol 95 + creator 30 bps on curve trades


class Coin:
    """Tape of one mint, built from the batches the harness sends."""

    __slots__ = (
        "mint", "create_slot", "creator", "vq0", "vt0", "dev_buy", "dev_sold",
        "trades", "buyers", "bought", "sold_by_others", "last_trade_slot",
        "recent", "peak_bps", "trough_bps", "done",
    )

    def __init__(self, mint, create_slot, creator, vq0, vt0):
        self.mint = mint
        self.create_slot = create_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.dev_sold = False
        self.trades = 0
        self.buyers = set()
        self.bought = 0
        self.sold_by_others = 0
        self.last_trade_slot = create_slot
        self.recent = []  # (slot, is_buy, sol, user), oldest first
        self.peak_bps = BPS  # best price vs create, in bps (10000 = create price)
        self.trough_bps = BPS  # lowest price since the peak
        self.done = False


class Held:
    """Bookkeeping for one open position."""

    __slots__ = ("opened_slot", "tx_paid", "best", "took_partial", "dev_sold_at_open")

    def __init__(self, opened_slot, tx_paid, dev_sold_at_open):
        self.opened_slot = opened_slot
        self.tx_paid = tx_paid
        self.best = 0
        self.took_partial = False
        self.dev_sold_at_open = dev_sold_at_open


def sell_value(tokens, vq, vt):
    """Lamports a sell of `tokens` against (vq, vt) pays after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    quote = (tokens * vq) // (vt + tokens)
    return quote - (quote * CURVE_FEE_BPS + BPS - 1) // BPS


def price_bps(vq, vt, vq0, vt0):
    """Current price as bps of the create price (10000 = unchanged)."""
    if vt <= 0 or vq0 <= 0:
        return BPS
    return (vq * vt0 * BPS) // (vt * vq0)


class Bot:
    def __init__(self):
        self.coins = {}   # mint -> Coin, first-seen order
        self.held = {}    # mint -> Held
        self.selling = set()  # mints with a sell in flight

    # -- tape -----------------------------------------------------------------
    def read_events(self, batch):
        for e in batch["events"]:
            kind = e["event"]
            if kind == "CreateEvent":
                self.coins[e["mint"]] = Coin(
                    e["mint"], e["slot"], e["creator"],
                    int(e["virtual_quote_reserves"]),
                    int(e["virtual_token_reserves"]),
                )
            elif kind == "TradeEvent":
                c = self.coins.get(e["mint"])
                if c is None:
                    continue
                sol = int(e["sol_amount"])
                c.trades += 1
                c.last_trade_slot = e["slot"]
                c.recent.append((e["slot"], e["is_buy"], sol, e["user"]))
                is_dev = e["user"] == c.creator
                if e["is_buy"]:
                    c.bought += sol
                    if is_dev and e["slot"] == c.create_slot:
                        c.dev_buy += sol
                    elif not is_dev:
                        c.buyers.add(e["user"])
                elif is_dev:
                    c.dev_sold = True
                else:
                    c.sold_by_others += sol
            else:  # CompleteEvent
                c = self.coins.get(e["mint"])
                if c is not None:
                    c.done = True

    def flow(self, c, slot):
        """Net lamports bought minus sold, and distinct buyers, over FLOW_WINDOW slots."""
        start = slot - FLOW_WINDOW
        while c.recent and c.recent[0][0] <= start:
            c.recent.pop(0)
        net = 0
        buyers = set()
        for (_, is_buy, sol, user) in c.recent:
            if is_buy:
                net += sol
                if user != c.creator:
                    buyers.add(user)
            else:
                net -= sol
        return net, len(buyers)

    def refresh_peaks(self, state, batch):
        """Update each coin's peak/trough price from this batch's marks."""
        marks = {}
        for m in batch["marks"]:
            marks[m["mint"]] = (int(m["virtual_quote_reserves"]),
                                int(m["virtual_token_reserves"]))
        for mint, c in self.coins.items():
            if c.done:
                continue
            mk = marks.get(mint)
            if mk is None:
                curve = state.curves.get(mint)
                if curve is None:
                    continue
                mk = (curve.virtual_quote_reserves, curve.virtual_token_reserves)
            p = price_bps(mk[0], mk[1], c.vq0, c.vt0)
            if p > c.peak_bps:
                c.peak_bps = p
                c.trough_bps = p
            elif p < c.trough_bps:
                c.trough_bps = p

    # -- fills ------------------------------------------------------------------
    def read_fills(self, state, batch):
        for f in batch["fills"]:
            if f["client_id"].startswith("_"):
                self.held.pop(f["mint"], None)
                self.selling.discard(f["mint"])
                continue
            h = self.held.get(f["mint"])
            if h is not None and f["status"] != "rejected":
                h.tx_paid += int(f["tx_fee_lamports"])
            if f["side"] == "buy" and f["status"] == "filled" and h is None:
                c = self.coins.get(f["mint"])
                self.held[f["mint"]] = Held(
                    f["slot"], int(f["tx_fee_lamports"]),
                    c.dev_sold if c is not None else False,
                )
        for mint in list(self.selling):
            pending_sell = any(
                p.order["mint"] == mint and p.order["side"] == "sell"
                for p in state.pending.values()
            )
            if not pending_sell:
                self.selling.discard(mint)
        for mint in list(self.held):
            if (mint not in state.positions and mint not in self.selling
                    and not any(p.order["mint"] == mint and p.order["side"] == "buy"
                                for p in state.pending.values())):
                del self.held[mint]

    # -- decisions ---------------------------------------------------------------
    def on_batch(self, state, batch):
        self.read_events(batch)
        self.read_fills(state, batch)
        self.refresh_peaks(state, batch)
        orders = []
        cap = state.hello["caps"]["max_orders_per_batch"]
        tx = state.tx_fee_lamports()
        marks = {}
        for m in batch["marks"]:
            marks[m["mint"]] = (int(m["virtual_quote_reserves"]),
                                int(m["virtual_token_reserves"]))

        def price_of(mint):
            mk = marks.get(mint)
            if mk is not None:
                return mk
            curve = state.curves.get(mint)
            if curve is None:
                return None
            return (curve.virtual_quote_reserves, curve.virtual_token_reserves)

        # Exits first: a position that must go outranks any new entry.
        for mint, pos in list(state.positions.items()):
            if len(orders) >= cap or mint in self.selling:
                continue
            h = self.held.get(mint)
            if h is None:
                c = self.coins.get(mint)
                h = Held(state.slot, tx, c.dev_sold if c is not None else False)
                self.held[mint] = h
            mk = price_of(mint)
            if mk is None:
                continue
            value = sell_value(pos.token_amount, mk[0], mk[1]) - tx
            basis = pos.cost_lamports + h.tx_paid
            if value > h.best:
                h.best = value
            exit_all = False
            if basis > 0:
                if (not h.took_partial
                        and value * BPS >= basis * (BPS + TP_PARTIAL_BPS)):
                    part = (pos.token_amount * TP_PARTIAL_FRAC) // BPS
                    if 0 < part < pos.token_amount:
                        orders.append({"side": "sell", "mint": mint,
                                       "token_amount": part,
                                       "max_slippage_bps": SELL_SLIPPAGE_BPS})
                        self.selling.add(mint)
                        h.took_partial = True
                        h.best = 0
                        continue
                if value * BPS >= basis * (BPS + TP_FULL_BPS):
                    exit_all = True
                if value * BPS <= basis * (BPS - SL_BPS):
                    exit_all = True
                if (h.best * BPS >= basis * (BPS + TRAIL_ARM_BPS)
                        and value * BPS <= h.best * (BPS - TRAIL_BPS)):
                    exit_all = True
            if state.slot - h.opened_slot >= MAX_HOLD_SLOTS:
                exit_all = True
            c = self.coins.get(mint)
            if c is not None:
                if c.dev_sold and not h.dev_sold_at_open:
                    exit_all = True
                if state.slot - c.last_trade_slot >= STALE_SLOTS:
                    exit_all = True
            if not exit_all:
                continue
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            self.selling.add(mint)
            if c is not None:
                c.done = True

        # Entries: sleeve A (early traction) then sleeve B (dip reclaim).
        free = state.free_cash_lamports() - tx * len(orders)
        open_count = state.committed_position_count()
        max_open = state.hello["caps"]["max_open_positions"]
        for c in list(self.coins.values()):
            if len(orders) >= cap:
                break
            if c.done:
                continue
            curve = state.curves.get(c.mint)
            if curve is None or curve.complete:
                continue
            if c.mint in state.positions or c.mint in self.selling:
                continue
            if any(p.order["mint"] == c.mint and p.order["side"] == "buy"
                   for p in state.pending.values()):
                continue
            age = state.slot - c.create_slot
            stake = 0
            if age <= MAX_AGE_A and open_count < max_open:
                # Sleeve A: young coin, real buyers, modest run-up, clean creator.
                rq = curve.real_quote_reserves
                if (rq >= MIN_REAL_A and c.dev_buy <= MAX_DEV_BUY
                        and not c.dev_sold and c.trades >= MIN_BUYERS_A
                        and len(c.buyers) >= MIN_BUYERS_A):
                    net, _ = self.flow(c, state.slot)
                    if net >= MIN_FLOW_A:
                        mk = price_of(c.mint)
                        if mk is not None:
                            runup = price_bps(mk[0], mk[1], c.vq0, c.vt0)
                            if (RUNUP_MIN_A <= runup - BPS <= RUNUP_MAX_A
                                    and c.sold_by_others * 2 <= c.bought):
                                stake = STAKE_A
            if stake == 0 and ENABLE_B and age <= MAX_AGE_B and open_count < max_open:
                # Sleeve B: ran up, fell back, now reclaiming with fresh flow.
                if c.trades >= MIN_TRADES_B and len(c.buyers) >= MIN_BUYERS_B:
                    dip = c.peak_bps - price_bps(*price_of(c.mint), c.vq0, c.vt0) \
                        if price_of(c.mint) is not None else 0
                    if dip >= DIP_MIN_BPS:
                        mk = price_of(c.mint)
                        cur = price_bps(mk[0], mk[1], c.vq0, c.vt0)
                        if cur - c.trough_bps >= RECLAIM_MIN_BPS:
                            net, _ = self.flow(c, state.slot)
                            if net > 0 and not c.dev_sold:
                                stake = STAKE_B
            if stake == 0:
                if age > MAX_AGE_B:
                    c.done = True
                continue
            amount = min(stake, state.max_buy_lamports(c.mint))
            if amount < MIN_BUY or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": c.mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            free -= amount + tx
            open_count += 1
        return orders


BOT = Bot()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
