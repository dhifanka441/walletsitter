# WalletSitter — an agent that sits your Solana wallet

> **Contest:** Built for the [Long Tail Hackathon](https://superteam.fun/earn/hackathon/long-tail) — CoinGecko API × Superteam Earn · **AI Agents** track.

Give WalletSitter a Solana wallet address. It **reads the wallet
from the chain** (native SOL + every SPL token account, both the
classic Token program and Token-2022), **prices every holding with
CoinGecko**, and issues a **health diagnosis** whose rules and
thresholds are printed on the report itself:

- **Net worth** — priced holdings only; unpriced tokens are listed
  with their raw balances and never given an invented value
- **Concentration** — the largest position's share of priced value,
  flagged over a declared 50% line
- **Dead positions** — priced positions under a declared $1 dust line
- **Stablecoin ratio** — share of priced value in recognised
  stablecoins, recognised **by mint address**, never by symbol
- **A one-line verdict** — the first matching rule from a printed
  rule table (EMPTY / UNPRICED / ONE-TOKEN WALLET / CONCENTRATED /
  DUST-HEAVY / DEFENSIVE / DIVERSIFIED)

And then it does the thing a one-shot tool does not: **it sits the
wallet.** Every check appends a dated snapshot to the wallet's
diary, and the next check reports **SINCE LAST CHECK** — net-worth
change, positions opened and closed, concentration drift. In
`--watch` mode it does this on its own, on an interval, and raises
a **change alert** whenever a declared threshold event occurs.

Every figure in a report traces to an input: the holdings table
shows the balance read and the price used, the verdict block prints
each rule **with the measured input it was tested against**, and
the sources block lists every URL fetched with its timestamp.

## Screenshots

![WalletSitter hero with the validator worked example](samples/shots/walletsitter-stage.png)

*The live demo's hero — "Is your wallet healthy?" — with the worked
example computed in the browser: a validator identity wallet worth
$136.78, verdict "ONE-TOKEN WALLET" (100% SOL).*

![Full WalletSitter page with the Jupiter diagnosis, diary and watch panel](samples/shots/walletsitter-result.png)

*The full page on the Jupiter Community Cold Wallet: a $375,489,585.13
diagnosis (73 positions, 28 priced / 45 declared unpriced, verdict
"ONE-TOKEN WALLET"), the five-snapshot diary with a −$1,186,600.80
(−0.32%) SINCE LAST CHECK drift, and the watch-mode panel.*

## How the agent acts on its own

WalletSitter is built to run unattended, and to be judged on the
AI Agents track's terms: *does it act reliably on its own, and are
its answers grounded in data?*

- **Watch mode.** `python3 run.py --watch-add <WALLET>` registers
  wallets on a watchlist; `python3 run.py --watch --interval 60`
  re-checks them every hour (interval is configurable; `--once`
  runs a single pass, e.g. from cron). Each pass appends diary
  snapshots and evaluates **declared threshold events**: a position
  opened or closed, concentration crossing the 50% flag line in
  either direction, net worth moving more than 5% since the last
  check, or the health verdict changing. Events are printed as an
  alert section in the pass output and appended, dated, to
  `diary/alerts.log`.
- **Reliability.** A wallet whose check fails — RPC refusal,
  CoinGecko error — is logged as failed with the error and skipped;
  the loop keeps sitting the other wallets. Nothing is fabricated
  to fill a gap, and every source (including which transport and
  endpoint actually answered) is recorded.
- **Grounding.** The diagnosis is pure arithmetic on two inputs —
  balances read from Solana RPC and prices returned by CoinGecko —
  under thresholds declared in `walletsitter/analyze.py` and
  printed on every report. The verdict block shows, per rule, the
  measured input next to the rule's line, and marks the rule that
  fired. There is no model between the data and the verdict that
  could hallucinate one.

## What makes this different

- **It is an agent with a memory, not a wallet viewer.** Explorers
  and portfolio pages show a wallet once. WalletSitter's diary and
  watch mode make the *change over time* the product: opened and
  closed positions, drifting concentration, verdict changes —
  reported against declared thresholds, unattended.
- **The verdict is rule-based and printed with its inputs.** No
  black-box score: six declared rules, first match wins, each
  shown with the measured value that was tested against it.
- **Unpriced means unpriced.** Tokens CoinGecko doesn't know are
  listed with raw balances and excluded from every ratio — the
  report states how much of the wallet that leaves unjudged,
  instead of pricing the long tail at a guessed $0 or dropping it.
- **Stablecoins are recognised by mint, not symbol.** Any token
  can call itself "USDC"; only the real mints count toward the
  stablecoin ratio.
- **Read-only by design.** It holds no keys, signs nothing, and
  moves no funds — an agent whose only action is to watch and
  report.

## Setup

Requirements: Python 3.11+ (standard library only — no dependencies
to install). The system `curl` binary is used only as a fallback
transport when the network cuts a large response mid-body.

```bash
git clone <this repo>
cd walletsitter
cp .env.example .env        # optional; see below
set -a; source .env; set +a # load the env vars into your shell
```

Configuration (all optional):

| Variable | Meaning |
| --- | --- |
| `COINGECKO_API_KEY` | CoinGecko Pro/Analyst API key. When set, all CoinGecko calls switch to `https://pro-api.coingecko.com` with this key. When unset, WalletSitter runs keyless (see below). |
| `SOLANA_RPC_URL` | Solana JSON-RPC endpoint. Defaults to the public mainnet RPC with a public fallback endpoint. |

Run it:

```bash
python3 run.py <WALLET>                    # check + diary + report
python3 run.py --diary <WALLET>            # the wallet's history
python3 run.py --watch-add <WALLET>        # register on watchlist
python3 run.py --watch --interval 60       # sit the watchlist
python3 run.py --watch --once              # one watch pass (cron)
```

Outputs: `out/report.txt` and `out/report.json` for a single check;
`diary/<wallet>.json` accumulates every check; `diary/alerts.log`
collects watch alerts. Responses are cached for 120 s in `cache/`
to respect the keyless rate limit; `--no-cache` forces fresh
fetches.

## How CoinGecko API is used

CoinGecko is WalletSitter's only price source. All access goes
through one client module (`walletsitter/coingecko.py`) — the
API-key switch lives in exactly one place there.

| Endpoint | Used for |
| --- | --- |
| `GET /coins/markets` (ids: solana) | The SOL/USD spot price — the wallet's native position |
| `GET /coins/list?include_platform=true` | Mint → coin-id map for every CoinGecko-listed Solana token (keyless tier 1; cached 1 h) |
| `GET /coins/markets` (ids, 250/call) | Price + name + symbol for every listed mint the wallet holds (keyless tier 1) |
| `GET /onchain/networks/solana/tokens/multi/{addresses}` | Price + name + symbol for every held mint, batched 30 per call (with API key) |
| GeckoTerminal public `GET /networks/solana/tokens/multi/{addresses}` | Batch price + metadata for **unlisted** mints in keyless mode, within a declared budget (tier 2, see below) |

**Keyless mode.** With no API key, the onchain per-address
endpoints return HTTP 401, and the classic `/simple/token_price`
route — verified 2026-12-03 — allows only **one** contract address
per request on the keyless tier, which cannot price a real wallet.
So keyless pricing runs in two declared tiers. **Tier 1 is the
CoinGecko API proper**: `/coins/list` maps mints to coin ids and
`/coins/markets` prices them 250 at a time. **Tier 2** covers
mints CoinGecko has not listed, via the **GeckoTerminal public
API** — CoinGecko's onchain data product — up to a declared
budget of **240 mints per check**; mints beyond the budget are
reported UNPRICED with that reason printed, never silently
dropped. On the 73-position Jupiter treasury wallet in
`samples/` the split was: 18 positions priced by the CoinGecko
API ($375.5M of the value), 10 more by tier 2, and 45 unknown
to every source — each group labelled in the report. Every priced row carries
its price source, and every fetch is listed in the report's
sources. Set `COINGECKO_API_KEY` and every mint is priced
directly through CoinGecko's onchain endpoints, no tiers, no
budget. A mint no source knows is reported UNPRICED with its raw
balance — never priced by invention.

Data attribution: every report carries "Data from CoinGecko API",
and the JSON report lists every source URL with its fetch
timestamp.

## How Solana is used

Solana is where the wallet lives, and WalletSitter reads the chain
itself (public Solana JSON-RPC, `walletsitter/solana.py`):

- `getBalance`: the wallet's native SOL.
- `getTokenAccountsByOwner` (jsonParsed) against **both** token
  programs — classic SPL Token and **Token-2022**, which much of
  the current long-tail supply uses — merged into one position per
  mint. Zero-balance accounts are dropped (an empty account is not
  a position); wrapped SOL is folded into the native SOL figure
  and declared on the report.
- The public RPC is the default endpoint, with a public fallback
  endpoint when the first refuses; large responses that the
  network cuts mid-body are re-fetched over a disclosed fallback
  transport, recorded in the sources.

## The diagnosis (declared on every report)

Recognised stablecoin mints: USDC, USDT, pyUSD, USDH, USDS,
USD1, FDUSD and bridged USDCet (`walletsitter/holdings.py`).

Thresholds, from `walletsitter/analyze.py`, applied exactly as
printed: dust line **$1.00**; concentration flag line **50%** of
priced value; one-token line **80%**; defensive stable line
**50%**. Verdict = first matching rule of: EMPTY → UNPRICED →
ONE-TOKEN WALLET (largest ≥ 80%) → CONCENTRATED (largest ≥ 50%) →
DUST-HEAVY (dead positions ≥ half of priced positions) →
DEFENSIVE (stablecoins ≥ 50%) → DIVERSIFIED. Watch-mode alert
lines: position opened/closed, concentration crossing 50% either
way, net worth moving **> 5%**, verdict change.

**What WalletSitter does NOT do** (also on every report): it does
not value unpriced tokens or NFTs, does not recognise stablecoins
beyond its named mint list, and does not give financial advice. It
holds no keys, signs nothing, and moves no funds.

## What was built during the hackathon (1–15 Dec 2026)

Everything: the chain reader, the CoinGecko pricing client, the
rule-based diagnosis, the diary and diffing, the watch mode with
threshold alerts, and this CLI. Built 3 December 2026.

## Project layout

```
run.py                  CLI entry point
walletsitter/
  coingecko.py          CoinGecko client (the one API-key switch)
  solana.py             Solana RPC wallet reads
  holdings.py           Account merging + known mints (wSOL, stables)
  analyze.py            Diagnosis rules + diary diffing
  diary.py              Per-wallet snapshot store
  watch.py              Watchlist, interval loop, threshold alerts
  report.py             Text + JSON rendering
  cli.py                Orchestration
samples/                Real sample runs (text + JSON)
```

## Status

Phase 1 (working core) — built 3 Dec 2026 for the hackathon.
Verified end-to-end keyless on real wallets of very different
shapes (see `samples/`):

- **Jupiter Community Cold Wallet** (public, labelled in
  Jupiter's own Feb 2025 community audit, republished in its
  Blockworks token-transparency filing) — 73 positions, 28
  priced / 45 unpriced, net worth $375.5M. Essentially a
  single-asset treasury: 1.70B JUP is 100.0% of priced value,
  stablecoin ratio 0.0%, verdict ONE-TOKEN WALLET (the tail is
  22 sub-$1 airdrop-spam leftovers). Diagnosis arithmetic
  spot-checked by hand against the raw balances and prices.
- **A validator identity wallet** — 40 positions, 6 priced / 34
  unpriced (an airdrop-spam tail, listed raw), net worth $136.78
  = 2.0882 SOL, verdict ONE-TOKEN WALLET at 100% concentration.
- **Diary diff** verified on repeat checks of both wallets
  (net-worth delta, concentration and stable-ratio drift), and
  **watch mode** verified with full `--once` passes over both
  wallets plus a failure-path pass (an invalid address is logged
  as CHECK FAILED and the loop continues); the threshold-event
  logic is unit-checked for all five event types.

Next: Analyst-key integration test, hosted live demo,
screenshots, demo video.
