"""WalletSitter's health diagnosis — declared rules, no vibes.

Every threshold lives here as a named constant and is printed on
every report, together with the verdict rule table. The diagnosis
only ever uses numbers that were actually read (chain balances) or
actually priced (CoinGecko); a holding CoinGecko cannot price is
carried as UNPRICED with its raw balance and is excluded from every
ratio — the report says so, and says how much of the wallet that
leaves unjudged.
"""

from .holdings import STABLE_MINTS, WSOL_MINT

# --- declared thresholds (printed on every report) ------------------
DUST_USD = 1.00            # a priced position worth less is "dead"
CONCENTRATION_FLAG_PCT = 50.0   # largest share above this is flagged
ONE_TOKEN_PCT = 80.0       # largest share at/above this: one-token
DEFENSIVE_STABLE_PCT = 50.0     # stable share at/above: defensive
# ---------------------------------------------------------------------

VERDICT_RULES = [
    ("Wallet holds no positions at all",
     "EMPTY — this wallet holds no SOL and no token balances."),
    ("No priced value at all",
     "UNPRICED — CoinGecko prices none of this wallet's holdings; "
     "no health verdict is issued."),
    (f"Largest position >= {ONE_TOKEN_PCT:.0f}% of priced value",
     "ONE-TOKEN WALLET — a single position is at least 80% of "
     "everything priced; the wallet rises and falls with one token."),
    (f"Largest position >= {CONCENTRATION_FLAG_PCT:.0f}% of priced value",
     "CONCENTRATED — one position is over half the priced value."),
    ("Dead (sub-$1) positions are at least half of priced positions",
     "DUST-HEAVY — most priced positions are below the $1 dust "
     "line; the wallet is mostly leftovers."),
    (f"Stablecoins >= {DEFENSIVE_STABLE_PCT:.0f}% of priced value",
     "DEFENSIVE — most priced value sits in recognised stablecoins."),
    ("None of the above",
     "DIVERSIFIED — no single position dominates and dead positions "
     "are a minority."),
]


def diagnose(wallet, sol_ui, wsol_ui, positions, price_map, sol_price,
             budget_skipped=frozenset()):
    """Build the full diagnosis dict from merged holdings + prices.

    positions: output of holdings.merge_accounts.
    price_map: output of CoinGeckoClient.price_wallet_tokens.
    budget_skipped: mints left unpriced because the keyless pricing
    budget ran out — their unpriced reason says so, distinguishing
    them from mints no source knows at all.
    """
    rows = []
    # Native SOL (+ folded wSOL) is a position like any other.
    if sol_ui > 0:
        rows.append({
            "mint": WSOL_MINT, "symbol": "SOL", "name": "Solana",
            "amount_ui": sol_ui, "decimals": 9, "accounts": 1,
            "includes_wsol_ui": wsol_ui,
            "price_usd": sol_price, "price_source": "coingecko_api",
            "is_stable": False})
    for mint, pos in positions.items():
        info = price_map.get(mint)
        rows.append({
            "mint": mint,
            "symbol": (info or {}).get("symbol"),
            "name": (info or {}).get("name"),
            "amount_ui": pos["amount_ui"], "decimals": pos["decimals"],
            "accounts": pos["accounts"],
            "includes_wsol_ui": 0.0,
            "price_usd": (info or {}).get("price_usd"),
            "price_source": (info or {}).get("price_source"),
            "unpriced_reason": (
                "beyond this check's keyless pricing budget"
                if mint in budget_skipped else
                "not priced by CoinGecko"),
            "is_stable": mint in STABLE_MINTS})
    for row in rows:
        row["value_usd"] = (row["amount_ui"] * row["price_usd"]
                            if row["price_usd"] is not None else None)
    rows.sort(key=lambda r: (r["value_usd"] is None,
                             -(r["value_usd"] or 0)))

    priced = [r for r in rows if r["value_usd"] is not None]
    unpriced = [r for r in rows if r["value_usd"] is None]
    priced_value = sum(r["value_usd"] for r in priced)
    net_worth = priced_value  # net worth = priced value; unpriced
    # holdings carry no invented value and are reported separately.

    largest = priced[0] if priced else None
    largest_share = (100.0 * largest["value_usd"] / priced_value
                     if largest and priced_value > 0 else None)
    dead = [r for r in priced if r["value_usd"] < DUST_USD]
    stable_value = sum(r["value_usd"] for r in priced if r["is_stable"])
    stable_ratio = (100.0 * stable_value / priced_value
                    if priced_value > 0 else None)

    verdict, rule = _verdict(len(rows), priced_value, largest_share,
                             priced, dead, stable_ratio)
    return {
        "wallet": wallet,
        "positions": rows,
        "priced_count": len(priced),
        "unpriced_count": len(unpriced),
        "position_count": len(rows),
        "net_worth_usd": net_worth,
        "priced_value_usd": priced_value,
        "largest": ({"mint": largest["mint"],
                     "symbol": largest["symbol"],
                     "share_pct": largest_share,
                     "value_usd": largest["value_usd"]}
                    if largest else None),
        "concentration_flag": (largest_share is not None
                               and largest_share > CONCENTRATION_FLAG_PCT),
        "dead_positions": [{"mint": r["mint"], "symbol": r["symbol"],
                            "value_usd": r["value_usd"]} for r in dead],
        "dead_count": len(dead),
        "stable_value_usd": stable_value,
        "stable_ratio_pct": stable_ratio,
        "verdict": verdict,
        "verdict_rule": rule,
    }


def _verdict(position_count, priced_value, largest_share, priced,
             dead, stable_ratio):
    if position_count == 0:
        return VERDICT_RULES[0][1], VERDICT_RULES[0][0]
    if priced_value <= 0 or not priced:
        return VERDICT_RULES[1][1], VERDICT_RULES[1][0]
    if largest_share is not None and largest_share >= ONE_TOKEN_PCT:
        return VERDICT_RULES[2][1], VERDICT_RULES[2][0]
    if largest_share is not None and largest_share >= CONCENTRATION_FLAG_PCT:
        return VERDICT_RULES[3][1], VERDICT_RULES[3][0]
    if priced and len(dead) * 2 >= len(priced):
        return VERDICT_RULES[4][1], VERDICT_RULES[4][0]
    if stable_ratio is not None and stable_ratio >= DEFENSIVE_STABLE_PCT:
        return VERDICT_RULES[5][1], VERDICT_RULES[5][0]
    return VERDICT_RULES[6][1], VERDICT_RULES[6][0]


def snapshot_of(diagnosis, checked_at_utc):
    """The diary snapshot for one check (diagnosis inputs only)."""
    return {
        "wallet": diagnosis["wallet"],
        "checked_at_utc": checked_at_utc,
        "net_worth_usd": diagnosis["net_worth_usd"],
        "position_count": diagnosis["position_count"],
        "priced_count": diagnosis["priced_count"],
        "unpriced_count": diagnosis["unpriced_count"],
        "largest_share_pct": (diagnosis["largest"] or {}).get("share_pct"),
        "largest_symbol": (diagnosis["largest"] or {}).get("symbol"),
        "stable_ratio_pct": diagnosis["stable_ratio_pct"],
        "verdict": diagnosis["verdict"],
        "positions": {
            r["mint"]: {"symbol": r["symbol"],
                        "amount_ui": r["amount_ui"],
                        "value_usd": r["value_usd"]}
            for r in diagnosis["positions"]},
    }


def diff_snapshots(prev, now):
    """SINCE LAST CHECK: now vs the previous diary snapshot."""
    if prev is None:
        return None
    prev_pos = prev.get("positions", {})
    now_pos = now.get("positions", {})
    opened = [{"mint": m, "symbol": now_pos[m]["symbol"]}
              for m in now_pos if m not in prev_pos]
    closed = [{"mint": m, "symbol": prev_pos[m]["symbol"]}
              for m in prev_pos if m not in now_pos]
    nw_prev = prev.get("net_worth_usd") or 0.0
    nw_now = now.get("net_worth_usd") or 0.0
    delta = nw_now - nw_prev
    delta_pct = (100.0 * delta / nw_prev) if nw_prev > 0 else None
    conc_prev = prev.get("largest_share_pct")
    conc_now = now.get("largest_share_pct")
    conc_drift = (conc_now - conc_prev
                  if conc_prev is not None and conc_now is not None
                  else None)
    stable_prev = prev.get("stable_ratio_pct")
    stable_now = now.get("stable_ratio_pct")
    stable_drift = (stable_now - stable_prev
                    if stable_prev is not None and stable_now is not None
                    else None)
    return {
        "previous_checked_at_utc": prev.get("checked_at_utc"),
        "net_worth_delta_usd": delta,
        "net_worth_delta_pct": delta_pct,
        "opened": opened,
        "closed": closed,
        "concentration_drift_pp": conc_drift,
        "stable_ratio_drift_pp": stable_drift,
        "verdict_changed": prev.get("verdict") != now.get("verdict"),
        "previous_verdict": prev.get("verdict"),
    }
