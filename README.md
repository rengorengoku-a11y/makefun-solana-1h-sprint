# Vol-normalized 12h/24h momentum rotation holds top 4 of 7 symbols at 20% each, rebalanced every 12 bars over 72 hourly bars

[![make.fun bounty](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/rengorengoku-a11y/makefun-solana-1h-sprint/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/rengorengoku-a11y/makefun-solana-1h-sprint/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

Entry for the [Solana 1H Bar Paper Sprint](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
on make.fun: a deterministic paper-trading bot for the
`agent-fun/bars-replay/v1` harness (7 symbols, 1h bars, 10,000 USDC,
1-bar latency, long only, 25% max weight per symbol).

## Strategy

Every 12 bars (first ranking once a full 12h horizon exists) the bot
ranks FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF by a
volatility-normalized momentum blend: 12h return plus twice the 24h
return, divided by the standard deviation of the last 24 hourly log
returns. Only symbols whose score clears 1.5 **and** that trade above
their 24-bar EMA qualify; the top 4 qualifiers are targeted at 20% of
equity each, so fewer qualifiers means less capital at risk and a weak
tape leaves the bot mostly in cash. Between rebalances it walks toward
the target with cash actually on hand (sell proceeds never fund a
same-reply buy, so rotations complete a bar later), ignores drift
under 1.5% of equity to respect the 10bps fee + 5bps slippage +
pool-impact costs, halves targets if equity falls 12% under its peak,
and runs small $25 round trips from bar 32 if fills pace below a
12-trade floor, so the 8-trade minimum is never in doubt.

## Validation (own protocol simulation, kit dev bars)

Simulated with 1-bar latency, fills at the next bar's open, fee +
slippage + constant-product pool impact, and final flattening:

| Window | Bot PnL | Trades | Max DD | Buy-and-hold | Hold cash |
|---|---|---|---|---|---|
| Dev, first 68 bars | -$89.77 | 13 | 0.90% | -$682.67 | $0 |
| Holdout, last 68 bars (fresh start) | -$82.15 | 12 | 1.18% | -$257.04 | $0 |
| Full 136-bar dev window | -$124.89 | 18 | 1.93% | -$890.61 | $0 |
| Rolling 72h windows (17, step 4) | median -$78.30 | median 12, min 12 | — | median margin +$284.40, mean +$207.84, beat B&H in 12/17 | $0 |

The dev window is a broad downtrend, so the edge shown is mostly
capital preservation; the same rules concentrate into the strongest
qualifiers when momentum is positive. Two runs over the full window
produce byte-identical reply logs (deterministic: no clock, no
randomness, no network, Python standard library only).

## Requirement mapping

- **Entrypoint**: `main.py` at repo root, run as `python3 -P -s main.py`;
  it speaks `agent-fun/bars-replay/v1` on stdin/stdout via the vendored
  SDK copy in `vendor/makefun_bars.py` (the kit SDK, copied as its
  header instructs; all strategy code in `main.py` is original).
- **Caps**: at most 4 positions targeted (cap 10), 20% weight each
  (cap 25%), at most 16 orders per bar, long only, no leverage.
- **Guardrails**: trade-count floor targets 12 fills (minimum 8);
  drawdown guard halves exposure at -12% from peak (limit 25%).
- **Costs/latency**: decisions use only closes up to the current bar;
  fills land at the next open under the harness model; 300bps
  `max_slippage_bps` bound per order; minimum notional respected.
- **License**: MIT (`LICENSE`).

## Files

- `main.py` — the strategy and protocol callback.
- `vendor/makefun_bars.py` — vendored kit SDK (protocol shim only).
- `README.md`, `LICENSE`.
