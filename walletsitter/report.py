"""WalletSitter report rendering (text + JSON).

Grounding rule: every diagnosis line traces to its inputs. The
holdings table shows the balance read from the chain and the price
used; the diagnosis block shows each metric with the numbers it was
computed from; the verdict block prints every rule together with
the measured input that rule was tested against and marks the one
that fired; and the sources block lists every URL fetched, with
its timestamp. Nothing in the report is a number without a source.
"""

import json

from .analyze import (CONCENTRATION_FLAG_PCT, DEFENSIVE_STABLE_PCT,
                      DUST_USD, ONE_TOKEN_PCT, VERDICT_RULES)
from .holdings import STABLE_MINTS

LIMITS = [
    "Net worth counts PRICED holdings only. Unpriced tokens are "
    "listed with their raw balances and carry no invented value, "
    "so a wallet heavy in unlisted tokens is worth more than the "
    "figure printed here — by an amount nobody can honestly state.",
    "CoinGecko prices fungible tokens. NFT / collectible positions "
    "(typically 0-decimal, amount 1) are not priced by these "
    "endpoints and appear under UNPRICED.",
    "Stablecoin ratio recognises stablecoins by mint address from "
    "a short named list (USDC, USDT, pyUSD, USDH, USDS, USD1, "
    "FDUSD, bridged USDCet) — never by symbol, which any token "
    "can fake.",
    "Prices are CoinGecko spot prices at check time; in keyless "
    "mode, tokens CoinGecko has not listed are priced via the "
    "GeckoTerminal public API (CoinGecko's onchain product) "
    "within a declared per-check budget, and every row carries "
    "its price source. Prices move between checks, which is "
    "exactly what the diary records.",
    "This is a read-only health check, not financial advice. "
    "WalletSitter holds no keys and signs nothing.",
]


def _money(v):
    return "—" if v is None else f"${v:,.2f}"


def _pct(v):
    return "—" if v is None else f"{v:.1f}%"


def _rule_inputs(d):
    """Measured input each verdict rule was tested against."""
    largest = (d["largest"] or {}).get("share_pct")
    return [
        f"positions = {d['position_count']}",
        f"priced value = {_money(d['priced_value_usd'])}",
        f"largest share = {_pct(largest)} (line: {ONE_TOKEN_PCT:.0f}%)",
        f"largest share = {_pct(largest)} "
        f"(line: {CONCENTRATION_FLAG_PCT:.0f}%)",
        f"dead positions = {d['dead_count']} of {d['priced_count']} "
        f"priced (line: at least half)",
        f"stablecoin ratio = {_pct(d['stable_ratio_pct'])} "
        f"(line: {DEFENSIVE_STABLE_PCT:.0f}%)",
        "—",
    ]


def render_text(d, checked_at_utc, diff, sources):
    L = []
    L.append("=" * 72)
    L.append("WALLETSITTER — wallet health check")
    L.append(f"Wallet:  {d['wallet']}")
    L.append(f"Checked: {checked_at_utc} (UTC)")
    L.append("=" * 72)

    L.append("")
    L.append("HOLDINGS (priced, largest first)")
    L.append(f"{'TOKEN':<14}{'AMOUNT':>18}{'PRICE':>14}"
             f"{'VALUE':>16}{'SHARE':>8}")
    priced_value = d["priced_value_usd"] or 0
    for r in d["positions"]:
        if r["value_usd"] is None:
            continue
        share = (100.0 * r["value_usd"] / priced_value
                 if priced_value > 0 else 0)
        sym = r["symbol"] or r["mint"][:8] + "…"
        L.append(f"{sym:<14}{r['amount_ui']:>18,.4f}"
                 f"{r['price_usd']:>14,.6g}"
                 f"{r['value_usd']:>16,.2f}{share:>7.1f}%")
        if r.get("includes_wsol_ui"):
            L.append(f"  (SOL figure folds in {r['includes_wsol_ui']:,.4f} "
                     "wrapped SOL — the same asset, merged and declared)")

    unpriced = [r for r in d["positions"] if r["value_usd"] is None]
    if unpriced:
        L.append("")
        L.append("UNPRICED TOKENS (CoinGecko does not price these; "
                 "raw balances only, no value invented)")
        for r in unpriced:
            sym = r["symbol"] or "?"
            L.append(f"  {sym:<12} {r['amount_ui']:>18,.4f}  "
                     f"mint {r['mint']}  "
                     f"({r['accounts']} account(s)) — "
                     f"{r.get('unpriced_reason', 'not priced')}")

    L.append("")
    L.append("DIAGNOSIS")
    L.append(f"  Net worth (priced holdings): {_money(d['net_worth_usd'])}")
    L.append(f"  Positions: {d['position_count']} total — "
             f"{d['priced_count']} priced, {d['unpriced_count']} unpriced")
    if d["largest"]:
        flag = "  <-- OVER the concentration flag line" \
            if d["concentration_flag"] else ""
        L.append(f"  Concentration: largest position "
                 f"{d['largest']['symbol'] or d['largest']['mint'][:8]} "
                 f"= {_pct(d['largest']['share_pct'])} of priced value "
                 f"({_money(d['largest']['value_usd'])}){flag}")
    else:
        L.append("  Concentration: no priced positions")
    dead_names = ", ".join(
        f"{x['symbol'] or x['mint'][:8]} ({_money(x['value_usd'])})"
        for x in d["dead_positions"][:25])
    if d["dead_count"] > 25:
        dead_names += (f", … and {d['dead_count'] - 25} more "
                       "(full list in report.json)")
    L.append(f"  Dead positions (< ${DUST_USD:.2f} each): "
             f"{d['dead_count']}"
             + (f": {dead_names}" if d["dead_positions"] else ""))
    L.append(f"  Stablecoin ratio: {_pct(d['stable_ratio_pct'])} "
             f"of priced value ({_money(d['stable_value_usd'])} in "
             f"recognised stablecoins)")

    L.append("")
    L.append("VERDICT")
    L.append(f"  {d['verdict']}")
    L.append(f"  Fired rule: {d['verdict_rule']}")
    L.append("")
    L.append("VERDICT RULES (first match wins — each rule printed "
             "with the measured input it was tested against)")
    inputs = _rule_inputs(d)
    for i, ((condition, text), measured) in enumerate(
            zip(VERDICT_RULES, inputs)):
        fired = ">>>" if d["verdict"] == text else "   "
        L.append(f" {fired} {i + 1}. IF {condition} "
                 f"[measured: {measured}]")
        L.append(f"        THEN {text}")

    if diff is not None:
        L.append("")
        L.append("SINCE LAST CHECK "
                 f"({diff['previous_checked_at_utc']})")
        delta = diff["net_worth_delta_usd"]
        dpct = diff["net_worth_delta_pct"]
        L.append(f"  Net worth: {delta:+,.2f} USD"
                 + (f" ({dpct:+.2f}%)" if dpct is not None else ""))
        if diff["opened"]:
            L.append("  Opened: " + ", ".join(
                x["symbol"] or x["mint"] for x in diff["opened"]))
        if diff["closed"]:
            L.append("  Closed: " + ", ".join(
                x["symbol"] or x["mint"] for x in diff["closed"]))
        if diff["concentration_drift_pp"] is not None:
            L.append(f"  Concentration drift: "
                     f"{diff['concentration_drift_pp']:+.1f} pp")
        if diff["stable_ratio_drift_pp"] is not None:
            L.append(f"  Stablecoin ratio drift: "
                     f"{diff['stable_ratio_drift_pp']:+.1f} pp")
        if diff["verdict_changed"]:
            L.append(f"  Verdict changed (was: "
                     f"{diff['previous_verdict']})")
        if not (diff["opened"] or diff["closed"]
                or diff["verdict_changed"]) and abs(delta) < 0.005:
            L.append("  No material change since the last check.")

    L.append("")
    L.append("THRESHOLDS (declared, applied exactly as printed)")
    L.append(f"  Dust line: a priced position under ${DUST_USD:.2f} "
             "is a dead position")
    L.append(f"  Concentration flag line: "
             f"{CONCENTRATION_FLAG_PCT:.0f}% of priced value")
    L.append(f"  Stablecoins recognised by mint: "
             f"{', '.join(sorted(set(STABLE_MINTS.values())))}")

    L.append("")
    L.append("LIMITS")
    for line in LIMITS:
        L.append(f"  - {line}")

    L.append("")
    L.append("SOURCES (every figure traces to one of these)")
    for s in sources:
        where = s.get("method") or s.get("url", "")
        cache = " [cache]" if s.get("from_cache") else ""
        transport = s.get("transport", "")
        L.append(f"  - [{s['kind']}] {where} @ {s['fetched_at_utc']}"
                 f"{cache} {transport}".rstrip())
    L.append("")
    L.append("Data from CoinGecko API")
    return "\n".join(L) + "\n"


def render_json(d, checked_at_utc, diff, sources):
    payload = {
        "tool": "WalletSitter",
        "wallet": d["wallet"],
        "checked_at_utc": checked_at_utc,
        "diagnosis": d,
        "since_last_check": diff,
        "thresholds": {
            "dust_usd": DUST_USD,
            "concentration_flag_pct": CONCENTRATION_FLAG_PCT,
            "one_token_pct": ONE_TOKEN_PCT,
            "defensive_stable_pct": DEFENSIVE_STABLE_PCT,
        },
        "limits": LIMITS,
        "sources": sources,
        "attribution": "Data from CoinGecko API",
    }
    return json.dumps(payload, indent=2, default=str) + "\n"


def render_diary(diary):
    """`--diary` history printout for one wallet."""
    L = [f"WalletSitter diary — {diary['wallet']}",
         f"{len(diary.get('snapshots', []))} check(s) on record", ""]
    for s in diary.get("snapshots", []):
        L.append(f"{s['checked_at_utc']}  net worth "
                 f"{_money(s['net_worth_usd'])}  positions "
                 f"{s['position_count']} ({s['priced_count']} priced, "
                 f"{s['unpriced_count']} unpriced)  largest "
                 f"{_pct(s['largest_share_pct'])}  stables "
                 f"{_pct(s['stable_ratio_pct'])}")
        L.append(f"    verdict: {s['verdict']}")
    return "\n".join(L) + "\n"
