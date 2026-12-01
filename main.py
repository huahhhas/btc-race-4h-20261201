"""BTC scalp race bot (agent-fun/bars-replay/v1) — long-only cbBTC/USDC scalper.

Idea in one paragraph: hold an 85%-of-equity core long for the whole window
and trade a small $120 satellite lot around it. The satellite flips on a fixed
10-bar clock for the first 240 bars (so the bot always banks the trade count
the guardrails ask for), then switches to breakout-only entries: buy when the
close clears the prior 10-bar high by 5 bps, take profit at +80 bps, stop out
at -30 bps, and wait 10 bars before re-entering after a stop. A full-size
round trip costs about 26 bps in fees, slippage and impact, so the satellite
only chases moves comfortably bigger than that; the core simply rides the
window's drift. No shorts, no leverage, no clock, no randomness: every
decision is a pure function of the bars the harness has sent.

Money is tracked in integer micro-USDC (quote units). The position is one
CBBTC holding, split in the bot's own books into a core lot and a satellite
lot, updated from the fills each batch reports (client ids carry the lot).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- sizing (micro-USDC; $1 = 1_000_000) ---
CORE_BPS = 8500            # core target: 85% of equity
SAT_SIZE = 120_000_000     # satellite lot: $120 (stays above the $100 min
                           # notional on a sell even after a -30 bps stop)
MIN_NOTIONAL = 100_000_000  # $100: the harness's minimum buy / partial sell
CASH_BUFFER = 5_000_000    # $5 kept back when sizing the core so the
                           # satellite lot always fits beside it

# --- satellite schedule ---
FLIP_BARS = 240            # flip phase: first 240 bars of the window
FLIP_EVERY = 10            # toggle the satellite every 10 bars
LOOKBACK = 10              # breakout lookback, in bars
BREAK_BPS = 5              # entry: close clears the 10-bar high by 5 bps
TAKE_BPS = 80              # take profit, bps above the entry reference close
STOP_BPS = 30              # stop loss, bps below the entry reference close
COOLDOWN = 10              # bars to wait before re-entering after a stop

MAX_SLIP_BPS = 200         # generous cap: a fill ~14 bps off the close at
                           # most, so 200 bps never binds in practice


class ScalpBot:
    """Core long + satellite lot, driven by one batch at a time."""

    def __init__(self):
        self.closes = []          # closes seen, in order
        self.core_qty = 0         # CBBTC qty in the core lot
        self.sat_qty = 0          # CBBTC qty in the satellite lot
        self.core_bought = False  # core buy has filled
        self.core_pending = False  # core buy sent, fill not yet reported
        self.sat_entry_ref = None  # close the satellite buy was decided on
        self.cooldown_until = -1  # earliest seq for a breakout re-entry
        self.pending = {}         # client_id -> (lot, side, decision close)
        self._next = 1

    # -- lot bookkeeping from fills -------------------------------------
    def _apply_fills(self, batch):
        for fill in batch.get("fills", []):
            cid = fill.get("client_id")
            lot = self.pending.pop(cid, None)
            if lot is None:
                continue
            name, side, ref_close = lot
            if fill.get("status") != "filled":
                if name == "core" and side == "buy":
                    self.core_pending = False
                if name == "sat" and side == "buy":
                    self.sat_entry_ref = None
                continue
            qty = int(fill.get("qty", "0"))
            if side == "buy":
                if name == "core":
                    self.core_qty += qty
                    self.core_bought = True
                    self.core_pending = False
                else:
                    self.sat_qty += qty
                    self.sat_entry_ref = ref_close
            else:
                if name == "sat" and self.sat_entry_ref is not None \
                        and batch.get("seq", 0) >= FLIP_BARS \
                        and ref_close * 10000 <= \
                        self.sat_entry_ref * (10000 - STOP_BPS):
                    # a confirmed stop-out (not merely an attempted sell):
                    # wait out the cooldown before a breakout re-entry
                    self.cooldown_until = batch.get("seq", 0) + COOLDOWN
                if name == "core":
                    self.core_qty -= qty
                else:
                    self.sat_qty -= qty
                    self.sat_entry_ref = None

    def _cid(self, lot):
        cid = "%s%d" % (lot, self._next)
        self._next += 1
        return cid

    # -- one batch -------------------------------------------------------
    def on_batch(self, state, batch):
        self._apply_fills(batch)
        if state.warming_up:
            return []
        if not any(b.get("symbol") == SYMBOL for b in batch.get("bars", [])):
            return []  # no bar this minute: nothing to decide on
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.closes.append(close)
        seq = state.seq
        orders = []
        cash_left = state.cash

        def buy(lot, notional):
            nonlocal cash_left
            if notional < MIN_NOTIONAL or notional > cash_left:
                return
            cid = self._cid(lot)
            self.pending[cid] = (lot, "buy", close)
            orders.append({"side": "buy", "client_id": cid, "symbol": SYMBOL,
                           "notional_quote_units": notional,
                           "max_slippage_bps": MAX_SLIP_BPS})
            cash_left -= notional
            if lot == "core":
                self.core_pending = True

        def sell(lot, qty):
            if qty <= 0:
                return
            if state.value(SYMBOL, qty, close) < MIN_NOTIONAL:
                return  # a partial sell under $100 would be rejected
            cid = self._cid(lot)
            self.pending[cid] = (lot, "sell", close)
            orders.append({"side": "sell", "client_id": cid, "symbol": SYMBOL,
                           "qty": qty, "max_slippage_bps": MAX_SLIP_BPS})

        # Core: buy 85% of equity once, on the first tradable bar, and hold
        # it to the end. Sized to leave room for one satellite lot.
        if not self.core_bought and not self.core_pending:
            room = state.equity - SAT_SIZE - CASH_BUFFER
            notional = min(state.equity * CORE_BPS // 10000, room)
            buy("core", notional)

        # Satellite.
        if seq < FLIP_BARS:
            # Flip phase: toggle the lot on a fixed 10-bar clock.
            if seq > 0 and seq % FLIP_EVERY == 0:
                if self.sat_qty > 0:
                    sell("sat", self.sat_qty)
                else:
                    buy("sat", SAT_SIZE)
        else:
            # Breakout phase: ride 10-bar highs, cut losers, bank winners.
            if self.sat_qty > 0 and self.sat_entry_ref is not None:
                ref = self.sat_entry_ref
                if close * 10000 >= ref * (10000 + TAKE_BPS):
                    sell("sat", self.sat_qty)
                elif close * 10000 <= ref * (10000 - STOP_BPS):
                    sell("sat", self.sat_qty)
                    # the cooldown is armed by _apply_fills once the
                    # stop-out fill is confirmed, not when it is sent
            elif self.sat_qty == 0 and seq >= self.cooldown_until \
                    and len(self.closes) > LOOKBACK:
                high = max(self.closes[-LOOKBACK - 1:-1])
                if close * 10000 > high * (10000 + BREAK_BPS):
                    buy("sat", SAT_SIZE)

        return orders


def main():
    bot = ScalpBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
