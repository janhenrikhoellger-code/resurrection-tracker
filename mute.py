"""Which coins never appear in the feed, on the site or in the Telegram channel.

muted.json maps keys to a reason:
- a contract address (mint): that exact coin
- "symbol:XYZ": every coin whose ticker is XYZ (case, "$" and punctuation ignored), e.g. our own token and its copycats
- "name:xyz": every coin whose name contains xyz (case, spaces and punctuation ignored)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load(path: Path = HERE / "muted.json") -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def reason(d: dict, muted: dict) -> str | None:
    """Why the coin is muted, or None. d is a feed/snapshot dict with mint, symbol, name."""
    mint = d.get("mint")
    if mint in muted:
        return muted[mint]
    sym, name = _norm(d.get("symbol")), _norm(d.get("name"))
    for key, why in muted.items():
        if key.startswith("symbol:") and sym and sym == _norm(key[7:]):
            return why
        if key.startswith("name:") and name and _norm(key[5:]) in name:
            return why
    return None


def is_muted(d: dict, muted: dict) -> bool:
    return reason(d, muted) is not None
