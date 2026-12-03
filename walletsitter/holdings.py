"""Holdings normalisation for WalletSitter.

Merges a wallet's token accounts into one position per mint and
attaches the small amount of mint knowledge the diagnosis needs:
which mints are wrapped SOL (priced as SOL, merged with the native
balance — the same asset, declared in the report) and which mints
are recognised USD stablecoins (the stablecoin-ratio input).
"""

WSOL_MINT = "So11111111111111111111111111111111111111112"

# Recognised USD stablecoins on Solana, by mint. Deliberately a
# short, named list: a token is only counted as a stablecoin if its
# mint is here — never by symbol matching, which any token can fake.
STABLE_MINTS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo": "pyUSD",
    "USDH1SM1ojwWUga67PGrgFWUHibbjqMvuMaDkRJTgkX": "USDH",
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA": "USDS",
    "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB": "USD1",
    "9zNQRsGLjNKwCUU5Gq5LR8beUCPzQMVMqKAi3SSZh54u": "FDUSD",
    "A9mUU4qviSctJVPJdBJWkb28deg915LYJKrzQ19ji3FM": "USDCet (bridged)",
}


def merge_accounts(sol_lamports, accounts):
    """(sol_ui, positions) from raw RPC reads.

    positions: {mint: {"mint", "amount_ui", "decimals", "accounts",
    "programs"}} with zero-balance accounts dropped (an empty token
    account is not a position). Wrapped SOL is folded into the
    native SOL figure and returned inside positions under the wSOL
    mint with "includes_wsol" noted by the caller via sol_ui.
    """
    sol_ui = sol_lamports / 1e9
    positions = {}
    for acc in accounts:
        if acc["ui_amount"] <= 0:
            continue
        pos = positions.setdefault(acc["mint"], {
            "mint": acc["mint"], "amount_ui": 0.0,
            "decimals": acc["decimals"], "accounts": 0,
            "programs": set()})
        pos["amount_ui"] += acc["ui_amount"]
        pos["accounts"] += 1
        pos["programs"].add(acc["program"])
    wsol = positions.pop(WSOL_MINT, None)
    wsol_ui = 0.0
    if wsol:
        wsol_ui = wsol["amount_ui"]
        sol_ui += wsol_ui
    for pos in positions.values():
        pos["programs"] = sorted(pos["programs"])
    return sol_ui, wsol_ui, positions
