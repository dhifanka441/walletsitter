"""WalletSitter's watch mode — the agent acting on its own.

A single check is a tool; sitting a wallet is the agent. Watch mode
keeps a watchlist (`watchlist.json`) and, on a configurable interval
loop, re-checks every registered wallet without being asked:
appends the diary snapshot, diffs against the previous check, and
raises a change alert whenever a declared threshold event occurs:

- a position opened or closed since the last check;
- concentration crossing the flag line (CONCENTRATION_FLAG_PCT,
  either direction — crossing into or out of the flagged zone);
- net worth moving more than WATCH_NET_WORTH_MOVE_PCT in either
  direction since the last check;
- the health verdict changing.

Alerts are printed in the watch pass output and appended, dated, to
`diary/alerts.log`. A wallet whose check fails (RPC or CoinGecko
error) is logged as failed with the error and skipped — the loop
keeps sitting the other wallets, and nothing is ever fabricated to
fill the gap.
"""

import json
import time
from pathlib import Path

from .analyze import CONCENTRATION_FLAG_PCT

# Declared watch threshold (printed wherever alerts are reported).
WATCH_NET_WORTH_MOVE_PCT = 5.0


def load_watchlist(path):
    path = Path(path)
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return list(data.get("wallets", []))


def save_watchlist(path, wallets):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"wallets": list(wallets)}, indent=2))


def threshold_events(prev, now, diff):
    """Declared threshold events between two snapshots.

    prev/now: diary snapshots; diff: analyze.diff_snapshots output.
    Returns a list of human-readable event strings (possibly empty).
    """
    events = []
    if prev is None:
        return ["BASELINE — first check of this wallet; "
                "diary started."]
    for pos in diff["opened"]:
        events.append(f"POSITION OPENED — {pos['symbol'] or pos['mint']}")
    for pos in diff["closed"]:
        events.append(f"POSITION CLOSED — {pos['symbol'] or pos['mint']}")
    conc_prev = prev.get("largest_share_pct")
    conc_now = now.get("largest_share_pct")
    if conc_prev is not None and conc_now is not None:
        was = conc_prev > CONCENTRATION_FLAG_PCT
        is_now = conc_now > CONCENTRATION_FLAG_PCT
        if is_now and not was:
            events.append(
                f"CONCENTRATION CROSSED UP — largest position "
                f"{conc_prev:.1f}% -> {conc_now:.1f}% of priced value, "
                f"over the {CONCENTRATION_FLAG_PCT:.0f}% flag line")
        elif was and not is_now:
            events.append(
                f"CONCENTRATION CROSSED DOWN — largest position "
                f"{conc_prev:.1f}% -> {conc_now:.1f}% of priced value, "
                f"back under the {CONCENTRATION_FLAG_PCT:.0f}% flag line")
    delta_pct = diff.get("net_worth_delta_pct")
    if delta_pct is not None and abs(delta_pct) > WATCH_NET_WORTH_MOVE_PCT:
        events.append(
            f"NET WORTH MOVED — {delta_pct:+.1f}% since last check "
            f"(alert line: >{WATCH_NET_WORTH_MOVE_PCT:.0f}%)")
    if diff.get("verdict_changed"):
        events.append("VERDICT CHANGED — health verdict differs from "
                      "the previous check")
    return events


def run_watch(check_fn, wallets, alerts_log,
              interval_minutes, once=False, sleep_fn=time.sleep,
              out=print):
    """The watch loop. check_fn(wallet) -> (diagnosis, snapshot,
    diff, prev_snapshot) and appends the diary snapshot itself.
    Failures are logged per wallet and never stop the loop."""
    pass_no = 0
    while True:
        pass_no += 1
        out(f"--- watch pass {pass_no}: {len(wallets)} wallet(s) ---")
        for wallet in wallets:
            try:
                diagnosis, snapshot, diff, prev = check_fn(wallet)
            except Exception as e:  # RPC / CoinGecko failure: log, skip
                line = (f"[{snapshot_time()}] CHECK FAILED {wallet}: "
                        f"{type(e).__name__}: {e}")
                out("  " + line)
                _append_log(alerts_log, line)
                continue
            events = threshold_events(prev, snapshot, diff)
            if events:
                out(f"  ALERT {wallet}:")
                for ev in events:
                    out(f"    - {ev}")
                    _append_log(alerts_log,
                                f"[{snapshot['checked_at_utc']}] "
                                f"{wallet}: {ev}")
            else:
                out(f"  {wallet}: no threshold events "
                    f"(net worth ${diagnosis['net_worth_usd']:,.2f})")
        if once:
            return
        out(f"--- sleeping {interval_minutes} min ---")
        sleep_fn(interval_minutes * 60)


def snapshot_time():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _append_log(path, line):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(line + "\n")
