"""WalletSitter orchestration.

One check, end to end:
  1. read the wallet from Solana RPC (SOL + both token programs),
  2. price every holding via the CoinGecko client,
  3. diagnose (declared rules only),
  4. diff against the previous diary snapshot,
  5. append the new snapshot to the diary,
  6. render the report.

Watch mode reuses the exact same check on an interval loop — the
agent behaviour is repetition plus threshold alerts, not a
different code path with different numbers.
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import diary as diary_mod
from . import report as report_mod
from . import watch as watch_mod
from .analyze import diagnose, diff_snapshots, snapshot_of
from .coingecko import CoinGeckoClient
from .holdings import merge_accounts
from .solana import SolanaRPC

BASE = Path(__file__).resolve().parent.parent
DEFAULT_DIARY_DIR = BASE / "diary"
DEFAULT_WATCHLIST = BASE / "watchlist.json"


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_wallet(wallet, cg, rpc, diary_dir):
    """Run one check. Returns (diagnosis, snapshot, diff, prev,
    sources_for_this_check). Appends the diary snapshot."""
    cg_mark = len(cg.sources)
    rpc_mark = len(rpc.sources)

    sol_lamports = rpc.sol_balance(wallet)
    accounts = rpc.token_accounts(wallet)
    sol_ui, wsol_ui, positions = merge_accounts(sol_lamports, accounts)

    price_map, budget_skipped = cg.price_wallet_tokens(
        list(positions.keys()))
    sol_row = cg.sol_market()
    sol_price = (float(sol_row["current_price"])
                 if sol_row.get("current_price") is not None else None)

    diagnosis = diagnose(wallet, sol_ui, wsol_ui, positions,
                         price_map, sol_price,
                         budget_skipped=budget_skipped)
    checked_at = _utcnow()
    snapshot = snapshot_of(diagnosis, checked_at)
    prev = diary_mod.previous_snapshot(diary_dir, wallet)
    diff = diff_snapshots(prev, snapshot)
    diary_mod.append(diary_dir, snapshot)
    sources = cg.sources[cg_mark:] + rpc.sources[rpc_mark:]
    return diagnosis, snapshot, diff, prev, sources


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="walletsitter",
        description="WalletSitter — an agent that sits a Solana "
                    "wallet: holdings from the chain, prices from "
                    "CoinGecko, a rule-based health diagnosis, and "
                    "a diary of every check.")
    ap.add_argument("wallet", nargs="?", help="wallet address to check")
    ap.add_argument("--diary", metavar="WALLET",
                    help="print the check history for a wallet")
    ap.add_argument("--watch", action="store_true",
                    help="run the watch loop over the watchlist")
    ap.add_argument("--watch-add", metavar="WALLET",
                    help="register a wallet on the watchlist")
    ap.add_argument("--watch-remove", metavar="WALLET",
                    help="remove a wallet from the watchlist")
    ap.add_argument("--watch-list", action="store_true",
                    help="list the watchlist")
    ap.add_argument("--interval", type=float, default=60.0,
                    help="watch interval in minutes (default 60)")
    ap.add_argument("--once", action="store_true",
                    help="with --watch: a single pass, then exit")
    ap.add_argument("--watchlist", default=str(DEFAULT_WATCHLIST),
                    help="watchlist file (default watchlist.json)")
    ap.add_argument("--diary-dir", default=str(DEFAULT_DIARY_DIR),
                    help="diary directory (default diary/)")
    ap.add_argument("--out", default=str(BASE / "out"),
                    help="report output dir (default out/)")
    ap.add_argument("--no-cache", action="store_true",
                    help="bypass the 120 s response cache")
    args = ap.parse_args(argv)

    diary_dir = Path(args.diary_dir)

    # -- watchlist management --------------------------------------
    if args.watch_add or args.watch_remove or args.watch_list:
        wallets = watch_mod.load_watchlist(args.watchlist)
        if args.watch_add:
            if args.watch_add not in wallets:
                wallets.append(args.watch_add)
            watch_mod.save_watchlist(args.watchlist, wallets)
            print(f"watching: {args.watch_add}")
        if args.watch_remove:
            wallets = [w for w in wallets if w != args.watch_remove]
            watch_mod.save_watchlist(args.watchlist, wallets)
            print(f"removed: {args.watch_remove}")
        if args.watch_list:
            print("\n".join(wallets) if wallets
                  else "(watchlist is empty)")
        return

    # -- diary history ----------------------------------------------
    if args.diary:
        print(report_mod.render_diary(
            diary_mod.load(diary_dir, args.diary)), end="")
        return

    cg = CoinGeckoClient(cache_dir=BASE / "cache",
                         use_cache=not args.no_cache)
    rpc = SolanaRPC()

    # -- watch loop ---------------------------------------------------
    if args.watch:
        wallets = watch_mod.load_watchlist(args.watchlist)
        if not wallets:
            print("watchlist is empty — add wallets with --watch-add",
                  file=sys.stderr)
            sys.exit(2)

        def _check(wallet):
            d, snap, diff, prev, _src = check_wallet(
                wallet, cg, rpc, diary_dir)
            return d, snap, diff, prev

        watch_mod.run_watch(
            _check, wallets, diary_dir / "alerts.log",
            interval_minutes=args.interval, once=args.once)
        return

    # -- single check -------------------------------------------------
    if not args.wallet:
        ap.print_help()
        sys.exit(2)
    diagnosis, snapshot, diff, prev, sources = check_wallet(
        args.wallet, cg, rpc, diary_dir)
    text = report_mod.render_text(diagnosis, snapshot["checked_at_utc"],
                                  diff, sources)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.txt").write_text(text)
    (out_dir / "report.json").write_text(report_mod.render_json(
        diagnosis, snapshot["checked_at_utc"], diff, sources))
    print(text, end="")
    print(f"(report written to {out_dir}/report.txt and report.json; "
          f"diary: {diary_mod.diary_path(diary_dir, args.wallet)})")
