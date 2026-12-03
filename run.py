#!/usr/bin/env python3
"""WalletSitter entry point.

    python3 run.py <WALLET>                  check + diary + report
    python3 run.py --diary <WALLET>          a wallet's check history
    python3 run.py --watch-add <WALLET>      register a wallet
    python3 run.py --watch [--interval 60] [--once]
                                             re-check the watchlist on
                                             a loop, alerting on
                                             threshold events

See README.md for setup, the diagnosis rules and how the data is
used.
"""
from walletsitter.cli import main

if __name__ == "__main__":
    main()
