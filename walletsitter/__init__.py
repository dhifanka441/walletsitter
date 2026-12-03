"""WalletSitter — an agent that sits a Solana wallet.

Reads a wallet's SOL + SPL holdings from Solana RPC, prices them
with the CoinGecko API, issues a rule-based health diagnosis, and
keeps a diary: every check is appended as a dated snapshot, and the
next check reports what changed since the last one.
"""
