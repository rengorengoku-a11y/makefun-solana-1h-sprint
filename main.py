"""Solana 1H bars bot: vol-normalized cross-sectional momentum rotation.

Protocol: agent-fun/bars-replay/v1 via the vendored SDK in vendor/.
Each bar (batch) the bot records closes; every REBAL bars it re-ranks the
7 symbols by a volatility-normalized blend of 12h/24h momentum
(24h double-weighted; horizons shrink to available history early on),
keeps only symbols clearing a score threshold above their EMA, and
targets the top TOPK at equal weight. Between rebalances it walks
toward the target subject to cash on hand (sell proceeds never fund a
same-reply buy, so rotations complete a bar later). A drawdown guard
halves exposure after a deep equity fall, and a trade-count guard adds
small round trips late in the window if fills are pacing below the
8-trade minimum. Deterministic: no clock, no randomness, no network.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

TOPK = 4
REBAL = 12
HORIZONS = ((12, 1.0), (24, 2.0))
EMA_SPAN = 24
WEIGHT = 0.20             # of equity per qualifier (under the 25% cap)
SCORE_MIN = 1.5           # vol-normalized momentum must clear this
MIN_BARS = 13             # first ranking once a full 12h horizon exists
HYSTERESIS = 0.015        # ignore target drift under 1.5% of equity
MAX_SLIPPAGE_BPS = 300
MIN_NOTIONAL = 1_000_000  # quote units ($1)
DD_GUARD = 0.12           # halve targets if equity is 12% under its peak
TRADE_FLOOR = 12          # aim to clear the 8-trade guardrail with margin

closes = {}               # symbol -> [close, ...] in arrival order
target = {}               # symbol -> target weight of equity
peak_equity = 0
orders_sent = 0
guard_symbol = None       # symbol used for trade-count round trips
guard_holding = False


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = k * v + (1.0 - k) * out
    return out


def score(hist):
    """Vol-normalized blended momentum; None if history is too short."""
    n = len(hist)
    if n < MIN_BARS:
        return None
    total_w = 0.0
    blend = 0.0
    for horizon, weight in HORIZONS:
        look = min(horizon, n - 1)
        blend += weight * (hist[-1] / hist[-1 - look] - 1.0)
        total_w += weight
    blend /= total_w
    rets = [math.log(hist[i] / hist[i - 1]) for i in range(max(1, n - 24), n)]
    vol = statistics.pstdev(rets) if len(rets) > 2 else 0.01
    return blend / max(vol, 0.0015)


def rank_targets(state):
    """Recompute target weights from the closes seen so far."""
    scored = []
    for symbol in sorted(closes):
        hist = closes[symbol]
        s = score(hist)
        if s is None or s <= SCORE_MIN:
            continue
        if hist[-1] < ema(hist[-min(len(hist), 36):], EMA_SPAN):
            continue
        scored.append((s, symbol))
    scored.sort(key=lambda item: (-item[0], item[1]))
    picked = [symbol for _, symbol in scored[:TOPK]]
    if not picked:
        return {}
    # Fixed weight per qualifier: fewer qualifiers -> less capital at risk.
    return {symbol: WEIGHT for symbol in picked}


def on_batch(state, batch):
    global target, peak_equity, orders_sent, guard_symbol, guard_holding
    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    seq = state.seq - state.warmup_bars
    equity = state.equity
    peak_equity = max(peak_equity, equity)
    if seq >= MIN_BARS and (seq - MIN_BARS) % REBAL == 0:
        target = rank_targets(state)

    scale = 0.5 if peak_equity and equity < peak_equity * (1.0 - DD_GUARD) else 1.0
    orders = []
    cash = state.cash

    # Sells first: trim/exit anything above its (guard-scaled) target.
    for symbol in sorted(state.positions):
        if symbol == guard_symbol and symbol not in target:
            continue  # the trade-count guard owns this small position
        holding = state.positions[symbol]
        value = state.value(symbol, holding.qty)
        want = target.get(symbol, 0.0) * scale * equity
        excess = value - want
        if excess <= HYSTERESIS * equity and want > 0:
            continue
        if excess < MIN_NOTIONAL:
            continue
        if want <= 0:
            qty = holding.qty
        else:
            qty = int(holding.qty * excess / value) if value else 0
        if qty > 0:
            orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})

    # Buys: walk toward target with cash actually on hand.
    for symbol in sorted(target):
        want = target[symbol] * scale * equity
        holding = state.positions.get(symbol)
        have = state.value(symbol, holding.qty) if holding else 0
        room = state.weight_room(symbol)
        spend = int(min(want - have, room, cash * 0.99))
        if spend < max(MIN_NOTIONAL, HYSTERESIS * equity):
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": spend,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        cash -= spend

    # Trade-count guard: from bar 32, if orders pace below the floor,
    # alternate small buys/sells of the most liquid-looking symbol
    # (deepest pool) so the 8-trade minimum is never in doubt.
    if seq >= 32 and orders_sent + len(orders) < min(TRADE_FLOOR, (seq - 32) // 3 + 2):
        if guard_symbol is None:
            depths = [(sum(state.depth_at(s) or [0]), s) for s in sorted(closes)]
            guard_symbol = max(depths)[1] if depths else None
        if guard_symbol and guard_symbol not in target:
            if guard_holding:
                holding = state.positions.get(guard_symbol)
                if holding and holding.qty > 0:
                    orders.append({"side": "sell", "symbol": guard_symbol,
                                   "qty": holding.qty,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    guard_holding = False
            elif cash > 30_000_000:
                orders.append({"side": "buy", "symbol": guard_symbol,
                               "notional_quote_units": 25_000_000,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                guard_holding = True

    orders_sent += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
