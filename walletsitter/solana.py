"""Solana onchain reads for WalletSitter (public JSON-RPC, stdlib).

WalletSitter's Solana integration is the chain itself: the wallet's
native SOL balance and every SPL token account it owns. Market APIs
cannot tell us what a wallet holds — only the chain can.

Reads:
- `getBalance` for native SOL.
- `getTokenAccountsByOwner` (jsonParsed) against BOTH token
  programs — the classic SPL Token program and Token-2022, which
  much of the current meme/long-tail supply uses. Accounts are
  merged per mint by the caller.

Endpoints: `SOLANA_RPC_URL` if set, else the public mainnet RPC
with the PublicNode public endpoint as fallback (verified from our
VM: api.mainnet-beta.solana.com answers server-side; the public RPC
rate-limits some methods, so a refused call retries on the fallback
before giving up). Every successful call is recorded in `sources`
with the endpoint actually used — provenance, never silent.
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
FALLBACK_RPC = "https://solana-rpc.publicnode.com"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
UA = {"User-Agent": "walletsitter/0.1", "Content-Type": "application/json"}


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SolanaRPC:
    def __init__(self):
        override = os.environ.get("SOLANA_RPC_URL", "").strip()
        self.endpoints = [override] if override else [DEFAULT_RPC,
                                                      FALLBACK_RPC]
        self.sources = []

    def _call_on(self, url, method, params):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method,
                   "params": params}
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(), headers=UA)
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.loads(r.read())
        if "error" in data:
            raise RuntimeError(json.dumps(data["error"]))
        return data["result"]

    def _call_curl(self, url, method, params):
        """Same POST via the system curl binary. Large jsonParsed
        responses (a big wallet's token accounts run to megabytes)
        get cut mid-body by this VM's egress proxy when read
        through Python's HTTP stack — the same failure the sibling
        projects' CoinGecko client works around this way. The
        transport used is recorded in the source entry."""
        import subprocess
        payload = json.dumps({"jsonrpc": "2.0", "id": 1,
                              "method": method, "params": params})
        proc = subprocess.run(
            ["curl", "-sS", "--max-time", "120",
             "-H", "Content-Type: application/json",
             "-H", f"User-Agent: {UA['User-Agent']}",
             "-d", "@-", url],
            input=payload.encode(), capture_output=True, timeout=150)
        if proc.returncode != 0:
            raise RuntimeError(
                f"curl transport: {proc.stderr.decode('utf-8', 'replace')[:150]}")
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
        if "error" in data:
            raise RuntimeError(json.dumps(data["error"]))
        return data["result"]

    def call(self, method, params, attempts=2):
        last_err = None
        for url in self.endpoints:
            for i in range(attempts):
                try:
                    result = self._call_on(url, method, params)
                    transport = "urllib"
                except (urllib.error.URLError, TimeoutError, OSError,
                        http.client.HTTPException, RuntimeError) as e:
                    last_err = str(e)
                    time.sleep(2 * (i + 1))
                    continue
                self.sources.append({
                    "kind": "solana_rpc", "url": url, "method": method,
                    "transport": transport,
                    "fetched_at_utc": _utcnow(), "from_cache": False})
                return result
            # urllib kept failing on this endpoint — try curl once
            # before moving on (large-response proxy cuts).
            try:
                result = self._call_curl(url, method, params)
            except (RuntimeError, ValueError, OSError) as e:
                last_err = str(e)
                continue
            self.sources.append({
                "kind": "solana_rpc", "url": url, "method": method,
                "transport": "curl",
                "fetched_at_utc": _utcnow(), "from_cache": False})
            return result
        raise RuntimeError(f"RPC {method} failed on all endpoints: "
                           f"{last_err}")

    def sol_balance(self, wallet):
        """Native SOL balance in lamports (int)."""
        return int(self.call("getBalance", [wallet])["value"])

    def token_accounts(self, wallet):
        """All token accounts owned by the wallet, both programs.

        Returns a list of {"mint", "amount_raw" (str), "decimals",
        "ui_amount" (float), "program"} — one row per token account;
        a wallet can hold several accounts of the same mint.
        """
        rows = []
        for program in (TOKEN_PROGRAM, TOKEN2022_PROGRAM):
            res = self.call("getTokenAccountsByOwner", [
                wallet,
                {"programId": program},
                {"encoding": "jsonParsed"}])
            for entry in res["value"]:
                info = entry["account"]["data"]["parsed"]["info"]
                amount = info["tokenAmount"]
                rows.append({
                    "mint": info["mint"],
                    "amount_raw": amount["amount"],
                    "decimals": int(amount["decimals"]),
                    "ui_amount": float(amount["uiAmount"] or 0),
                    "program": ("spl-token" if program == TOKEN_PROGRAM
                                else "token-2022"),
                })
        return rows
