"""Haelt den Feed ueber mehrere Scans hinweg fest.

    python update_feed.py <feed-ordner> <scan-raw-ordner> [--keep-days 14]

- Jeder Coin, der im neuen Scan RESURRECTED, COMEBACK oder TWITCHING ist, kommt mit seinem neuesten
  Snapshot in den Feed-Ordner (ein vorhandener wird ersetzt).
- Ist ein Coin im neuen Scan nicht mehr im Feed-Status, bleibt sein alter Snapshot stehen: das Ereignis
  hat stattgefunden, die Karte traegt ihr eigenes Datum.
- Snapshots, die aelter als keep-days sind, fliegen raus.
- Stummgeschaltete Coins (muted.json) kommen nie in den Feed.
- Jede Erkennung wird in log.jsonl neben dem Feed-Ordner protokolliert (fuer spaetere Auswertungen).
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from classify import classify
from mute import is_muted
from gecko import snapshot_from_json

HERE = Path(__file__).resolve().parent
FEED_STATUSES = ("RESURRECTED", "COMEBACK", "TWITCHING")


def update(feed_dir: Path, scan_dir: Path, keep_days: int = 14, muted_file: Path = HERE / "muted.json",
           now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    feed_dir.mkdir(parents=True, exist_ok=True)
    muted = json.loads(muted_file.read_text(encoding="utf-8")) if muted_file.exists() else {}
    log = feed_dir.parent / "log.jsonl"
    added, updated, removed = [], [], []
    lines = []
    for f in sorted(scan_dir.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        r = classify(snapshot_from_json(d))
        if r.status not in FEED_STATUSES or is_muted(d, muted):
            continue
        target = feed_dir / f"{d['mint']}.json"
        if target.exists():
            old = json.loads(target.read_text(encoding="utf-8"))
            if old["as_of"] >= d["as_of"]:
                continue
            updated.append(r.symbol)
        else:
            added.append(r.symbol)
        target.write_text(json.dumps(d), encoding="utf-8")
        lines.append(json.dumps({"as_of": d["as_of"], "mint": d["mint"], "symbol": r.symbol, "status": r.status,
                                 "volume_24h": r.volume_24h, "liquidity_usd": r.liquidity_usd,
                                 "dead_streak_days": r.dead_streak_days, "multiple": r.multiple}))
    for f in sorted(feed_dir.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        as_of = datetime.fromisoformat(d["as_of"].replace("Z", "+00:00"))
        if is_muted(d, muted) or now - as_of > timedelta(days=keep_days):
            f.unlink()
            removed.append(d.get("symbol") or d["mint"][:6])
    if lines:
        with log.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return {"added": added, "updated": updated, "removed": removed}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed_dir")
    ap.add_argument("scan_dir")
    ap.add_argument("--keep-days", type=int, default=14)
    a = ap.parse_args()
    res = update(Path(a.feed_dir), Path(a.scan_dir), a.keep_days)
    print(f"Feed: neu {res['added'] or '-'}, aktualisiert {res['updated'] or '-'}, entfernt {res['removed'] or '-'}")


if __name__ == "__main__":
    main()
