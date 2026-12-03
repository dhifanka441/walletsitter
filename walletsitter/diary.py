"""WalletSitter's diary: one JSON file per wallet.

The agent behaviour of WalletSitter is that it does not just look
once — it sits the wallet. Every check appends a dated snapshot to
`diary/<wallet>.json`; the next check diffs against the previous
snapshot and reports what drifted. Snapshots store the diagnosis
inputs (per-mint amounts and priced values), never keys or anything
beyond the wallet's public on-chain state.
"""

import json
from pathlib import Path


def diary_path(diary_dir, wallet):
    return Path(diary_dir) / f"{wallet}.json"


def load(diary_dir, wallet):
    path = diary_path(diary_dir, wallet)
    if not path.exists():
        return {"wallet": wallet, "snapshots": []}
    return json.loads(path.read_text())


def previous_snapshot(diary_dir, wallet):
    diary = load(diary_dir, wallet)
    snaps = diary.get("snapshots", [])
    return snaps[-1] if snaps else None


def append(diary_dir, snapshot):
    path = diary_path(diary_dir, snapshot["wallet"])
    diary = load(diary_dir, snapshot["wallet"])
    diary.setdefault("snapshots", []).append(snapshot)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(diary, indent=2))
    return path
