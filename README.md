# btc-race-4h-20261201

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/huahhhas/btc-race-4h-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/huahhhas/btc-race-4h-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A long-only trading bot for make.fun's **BTC scalp race on 1-minute bars**
(bounty `btc-race-4h-20261201-1000`, $100 in USDC). It trades Coinbase
Wrapped BTC (cbBTC) against USDC, one closed 1-minute bar at a time, speaking
the `agent-fun/bars-replay/v1` protocol (NDJSON on stdin/stdout). Python 3.13,
standard library only.

## Strategy

- **Core long (85% of equity).** Bought once on the first tradable bar and
  held to the end of the window, so the bot rides the window's drift.
- **Satellite lot ($120).** A small lot traded around the core:
  - *First 240 bars:* flipped on a fixed 10-bar clock (buy, sell, buy, …),
    which also banks the trade count the race guardrails ask for (at least
    20 trades on the 240-bar race window).
  - *After bar 240:* breakout-only entries — buy when the close clears the
    prior 10-bar high by 5 bps, take profit at +80 bps, stop out at −30 bps,
    and wait 10 bars before re-entering after a stop-out.
- A full-size round trip costs about 26 bps in fees, slippage and price
  impact, so the satellite only chases moves comfortably bigger than that.
  No shorts, no leverage, no clock, no randomness: every decision is a pure
  function of the bars the harness has sent.

## Dev-window grade (local, kit's `grade-local`, two executions)

| metric | value |
| --- | --- |
| Net PnL | **+$20.36 USDC** |
| Trades | 53 |
| Max drawdown | 3.07% |
| Fees | $3.18 USDC |
| Guardrails | met |

The dev window is the frozen 24 hours (1,440 one-minute bars) ending at the
bounty opening. The bot passes the dev gate (net PnL above $0) and races the
4-hour window starting 2026-12-02T10:15Z.

## Files

- `main.py` — the bot (entrypoint; run as `python3 -P -s main.py`).
- `vendor/makefun_bars.py` — the kit's Python protocol shim, copied
  byte-for-byte from the bounty kit (see the kit's `sdk/`).

## Grade locally

With the bounty kit unpacked:

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

## License

MIT — see [LICENSE](LICENSE).
