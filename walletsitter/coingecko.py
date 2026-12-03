"""CoinGecko API client for WalletSitter.

ALL CoinGecko access goes through this module, and the API-key switch
lives in exactly one place: `CoinGeckoClient.__init__` reads
`COINGECKO_API_KEY` from the environment. (Mirrored from the sibling
Long Tail entries PoolMath / HypeTrace, so the hackathon Analyst key
drops into every project the same way.)

- Key set   -> Pro base URL (https://pro-api.coingecko.com/api/v3),
               header `x-cg-pro-api-key`.
- Key unset -> keyless public base (https://api.coingecko.com/api/v3),
               no auth header.

Pricing a wallet's tokens:
- Keyed mode prices and names every mint in one call per chunk via
  the onchain `tokens/multi` endpoint.
- Keyless mode works in two declared tiers, both verified
  2026-12-03. Tier 1 is the CoinGecko API proper: `/coins/list`
  (cached an hour) maps Solana mints to coin ids, and
  `/coins/markets` prices up to 250 ids per call — every
  CoinGecko-listed mint the wallet holds, priced in a handful of
  calls. (The classic `/simple/token_price` route cannot do this
  keyless: the keyless tier allows only ONE contract address per
  request there — error 10012.) Tier 2 covers the unlisted long
  tail via the GeckoTerminal public API `tokens/multi` endpoint —
  CoinGecko's onchain data product — up to a declared budget of
  KEYLESS_GT_BUDGET mints per check; mints beyond the budget are
  reported UNPRICED with that reason stated, never silently
  dropped. Every token's price carries its source, every response
  is recorded in `client.sources` with its full URL and fetch
  timestamp, and reports cite those URLs.

A token CoinGecko does not know is NOT priced by inventing a number:
it comes back absent from the price map and the report lists it as
UNPRICED with its raw on-chain balance.

Responses are cached on disk (default TTL 120 s) so repeated checks
do not burn the shared keyless rate limit.
"""

import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PRO_BASE = "https://pro-api.coingecko.com/api/v3"
PUBLIC_BASE = "https://api.coingecko.com/api/v3"
GT_BASE = "https://api.geckoterminal.com/api/v2"

UA = {"User-Agent": "walletsitter/0.1 (Long Tail hackathon, AI Agents track)",
      "accept": "application/json",
      # The egress proxy mangles gzip responses and drops chunked
      # identity transfers intermittently (IncompleteRead); identity
      # + retries is the combination that lands reliably.
      "Accept-Encoding": "identity"}

CHUNK = 30  # addresses per multi / token_price call
MARKETS_CHUNK = 250  # ids per /coins/markets call
KEYLESS_GT_BUDGET = 240  # max unlisted mints priced via GT per check
LIST_CACHE_TTL = 3600  # /coins/list changes slowly; cache it an hour


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


class CoinGeckoError(Exception):
    def __init__(self, status, url, body=""):
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.status = status
        self.url = url


class CoinGeckoClient:
    def __init__(self, cache_dir=None, cache_ttl=120, use_cache=True):
        # --- the one and only API-key switch -------------------------
        self.api_key = os.environ.get("COINGECKO_API_KEY", "").strip()
        if self.api_key:
            self.base = PRO_BASE
            self._auth = {"x-cg-pro-api-key": self.api_key}
            self.min_interval = 0.35          # Analyst plan: 500 calls/min
        else:
            self.base = PUBLIC_BASE
            self._auth = {}
            self.min_interval = 2.0           # keyless: shared, be gentle
        # -------------------------------------------------------------
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.cache_ttl = cache_ttl
        self.use_cache = use_cache
        self.sources = []                     # provenance log
        self._last_call = 0.0

    # -- low level ----------------------------------------------------
    def _throttle(self):
        wait = self.min_interval - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)

    def _fetch(self, url):
        """One fetch. Returns (status, data, transport).

        Transport is urllib — except when the connection is cut
        mid-body, which this VM's egress proxy does intermittently
        to Python's HTTP/1.1 chunked reads on larger responses
        (IncompleteRead, verified 2026-12-03: the same URLs succeed
        via curl). After repeated failures the system curl binary
        is used with identical headers, and the source entry
        records transport="curl" — disclosed, never silent.
        """
        last_err = None
        for attempt in range(3):
            self._throttle()
            req = urllib.request.Request(url,
                                         headers={**UA, **self._auth})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read()
                    status = r.status
                self._last_call = time.time()
                return status, json.loads(body), "urllib"
            except urllib.error.HTTPError as e:
                self._last_call = time.time()
                raise CoinGeckoError(
                    e.code, url, e.read().decode("utf-8", "replace"))
            except (urllib.error.URLError, TimeoutError, OSError,
                    http.client.HTTPException) as e:
                self._last_call = time.time()
                last_err = CoinGeckoError(
                    0, url, f"{type(e).__name__}: {e}")
                if attempt < 2:
                    time.sleep(3 * (attempt + 1))
        try:
            status, data = self._fetch_curl(url)
            return status, data, "curl"
        except CoinGeckoError:
            raise last_err

    def _fetch_curl(self, url):
        import subprocess
        args = ["curl", "-sS", "--max-time", "45",
                "-H", f"User-Agent: {UA['User-Agent']}",
                "-H", "accept: application/json",
                "-H", "Accept-Encoding: identity",
                "-w", "\n%{http_code}"]
        for k, v in self._auth.items():
            args += ["-H", f"{k}: {v}"]
        args.append(url)
        self._throttle()
        try:
            proc = subprocess.run(args, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise CoinGeckoError(0, url, f"curl transport failed: {e}")
        finally:
            self._last_call = time.time()
        out = proc.stdout.decode("utf-8", "replace")
        body, _, code = out.rpartition("\n")
        try:
            status = int(code.strip())
        except ValueError:
            raise CoinGeckoError(0, url,
                                 f"curl transport: {proc.stderr[:150]}")
        if status >= 400:
            raise CoinGeckoError(status, url, body[:200])
        try:
            return status, json.loads(body)
        except ValueError:
            raise CoinGeckoError(0, url, "curl transport: bad JSON")

    def get(self, url, source_kind="coingecko"):
        """GET a full URL with cache + provenance. Returns parsed JSON."""
        cache_file = None
        if self.use_cache and self.cache_dir:
            key = hashlib.sha1(url.encode()).hexdigest()
            cache_file = self.cache_dir / f"{key}.json"
            if cache_file.exists():
                age = time.time() - cache_file.stat().st_mtime
                if age < self.cache_ttl:
                    rec = json.loads(cache_file.read_text())
                    self.sources.append({**rec["source"], "from_cache": True})
                    return rec["data"]
        status, data, transport = None, None, "urllib"
        for attempt in range(3):
            try:
                status, data, transport = self._fetch(url)
                break
            except CoinGeckoError as e:
                if e.status == 429 and attempt < 2:
                    time.sleep(12 * (attempt + 1))
                    continue
                raise
        source = {"kind": source_kind, "url": url, "http_status": status,
                  "transport": transport,
                  "fetched_at_utc": _utcnow(), "from_cache": False}
        self.sources.append(source)
        if cache_file is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"source": source, "data": data}))
        return data

    # -- CoinGecko endpoints ------------------------------------------
    def cg(self, path, params=None):
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        return self.get(f"{self.base}{path}{qs}", "coingecko_api")

    def sol_market(self):
        """SOL/USD spot row from /coins/markets (keyless OK)."""
        rows = self.cg("/coins/markets", {
            "vs_currency": "usd", "ids": "solana",
            "price_change_percentage": "24h"})
        return rows[0] if rows else {}

    def token_prices_simple(self, mints):
        """Classic /simple/token_price/solana.

        NOTE (verified 2026-12-03): the keyless tier allows only
        ONE contract address per request (error 10012), so this
        route cannot price a wallet keyless; it is kept for
        single-token lookups. Returns {mint: price_usd}; mints
        CoinGecko does not list are simply absent — the caller
        treats absence as UNPRICED, never as an invented price.
        """
        out = {}
        for chunk in _chunks(list(mints), CHUNK):
            data = self.cg("/simple/token_price/solana", {
                "contract_addresses": ",".join(chunk),
                "vs_currencies": "usd"})
            for mint, vals in (data or {}).items():
                if vals and vals.get("usd") is not None:
                    out[mint] = float(vals["usd"])
        return out

    def tokens_multi_keyed(self, mints):
        """Onchain tokens/multi. Needs an API key (401 keyless).

        Returns {mint: {"price_usd", "name", "symbol"}}.
        """
        out = {}
        for chunk in _chunks(list(mints), CHUNK):
            data = self.cg(
                f"/onchain/networks/solana/tokens/multi/{','.join(chunk)}")
            for item in (data or {}).get("data", []):
                attrs = item.get("attributes", {})
                addr = attrs.get("address")
                price = attrs.get("price_usd")
                if addr and price is not None:
                    out[addr] = {"price_usd": float(price),
                                 "name": attrs.get("name"),
                                 "symbol": attrs.get("symbol")}
        return out

    # -- GeckoTerminal public fallback (keyless metadata) -------------
    def gt(self, path, params=None):
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        return self.get(f"{GT_BASE}{path}{qs}", "geckoterminal_public")

    def gt_tokens_multi(self, mints):
        """GT tokens/multi: name/symbol (+price) for metadata in
        keyless mode. Disclosed in provenance like every GT call in
        the sibling projects."""
        out = {}
        for chunk in _chunks(list(mints), CHUNK):
            data = self.gt(
                f"/networks/solana/tokens/multi/{','.join(chunk)}")
            for item in (data or {}).get("data", []):
                attrs = item.get("attributes", {})
                addr = attrs.get("address")
                if not addr:
                    continue
                price = attrs.get("price_usd")
                out[addr] = {
                    "price_usd": float(price) if price is not None else None,
                    "name": attrs.get("name"),
                    "symbol": attrs.get("symbol")}
        return out

    def coin_list_solana_map(self):
        """{mint: coin_id} for every CoinGecko-listed Solana token,
        from /coins/list?include_platform=true. Cached for
        LIST_CACHE_TTL (the list is ~4 MB and changes slowly)."""
        url = f"{self.base}/coins/list?include_platform=true"
        cache_file = None
        if self.use_cache and self.cache_dir:
            key = hashlib.sha1(url.encode()).hexdigest()
            cache_file = self.cache_dir / f"{key}.json"
            if cache_file.exists():
                age = time.time() - cache_file.stat().st_mtime
                if age < LIST_CACHE_TTL:
                    rec = json.loads(cache_file.read_text())
                    self.sources.append(
                        {**rec["source"], "from_cache": True})
                    return rec["data"]
        status, data, transport = self._fetch(url)
        source = {"kind": "coingecko_api", "url": url,
                  "http_status": status, "transport": transport,
                  "fetched_at_utc": _utcnow(), "from_cache": False}
        self.sources.append(source)
        mapping = {}
        for coin in data or []:
            addr = (coin.get("platforms") or {}).get("solana")
            if addr:
                mapping[addr] = coin["id"]
        if cache_file is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(
                {"source": source, "data": mapping}))
        return mapping

    def markets_by_ids(self, coin_ids):
        """{coin_id: markets row} via /coins/markets, 250 ids/call."""
        out = {}
        for chunk in _chunks(list(coin_ids), MARKETS_CHUNK):
            rows = self.cg("/coins/markets", {
                "vs_currency": "usd", "ids": ",".join(chunk),
                "per_page": MARKETS_CHUNK, "page": 1})
            for row in rows or []:
                out[row["id"]] = row
        return out

    # -- the one pricing entry point ----------------------------------
    def price_wallet_tokens(self, mints):
        """Price + name a list of mints.

        Returns (price_map, budget_skipped) where price_map is
        {mint: {"price_usd": float|None, "name", "symbol",
        "price_source": "coingecko_api"|"geckoterminal_public"}}
        and budget_skipped is the set of mints left unpriced
        because the keyless GT budget for this check ran out.
        A mint missing from every source is absent from price_map
        and NOT in budget_skipped: it is simply unknown.
        """
        mints = [m for m in dict.fromkeys(mints) if m]
        out = {}
        if not mints:
            return out, set()
        if self.api_key:
            for mint, info in self.tokens_multi_keyed(mints).items():
                out[mint] = {**info, "price_source": "coingecko_api"}
            return out, set()
        # Keyless tier 1: CoinGecko-listed mints via list + markets.
        mint2id = self.coin_list_solana_map()
        listed = [m for m in mints if m in mint2id]
        if listed:
            rows = self.markets_by_ids([mint2id[m] for m in listed])
            for mint in listed:
                row = rows.get(mint2id[mint])
                if row is None:
                    continue
                out[mint] = {
                    "price_usd": (float(row["current_price"])
                                  if row.get("current_price")
                                  is not None else None),
                    "name": row.get("name"),
                    "symbol": (row.get("symbol") or "").upper() or None,
                    "price_source": "coingecko_api"}
        # Keyless tier 2: the unlisted long tail via GT, budgeted.
        rest = [m for m in mints if m not in out]
        gt_part = rest[:KEYLESS_GT_BUDGET]
        skipped = set(rest[KEYLESS_GT_BUDGET:])
        if gt_part:
            meta = self.gt_tokens_multi(gt_part)
            for mint in gt_part:
                info = meta.get(mint)
                if info is None:
                    continue  # unknown to CoinGecko: UNPRICED
                out[mint] = {
                    "price_usd": info.get("price_usd"),
                    "name": info.get("name"),
                    "symbol": info.get("symbol"),
                    "price_source": ("geckoterminal_public"
                                     if info.get("price_usd")
                                     is not None else None)}
        return out, skipped
