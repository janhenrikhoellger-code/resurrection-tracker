"""Baut die Feed-Seite als eine einzige HTML-Datei.

  python site.py <ausgabe.html> <raw-ordner> [<raw-ordner> ...] [--preview]

Ohne --preview: Statusabfrage holt Live-Daten von GeckoTerminal im Browser (fuer die echte Domain).
Mit --preview: keine Live-Abrufe (in Claude-Vorschauen gesperrt), die Abfrage nutzt die eingebetteten Rohdaten.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from card import render_card
from classify import classify
from mute import is_muted
from gecko import snapshot_from_json

HERE = Path(__file__).resolve().parent
FEED_STATUSES = ("RESURRECTED", "COMEBACK", "TWITCHING")


def _load(dirs: list[Path]) -> dict[str, dict]:
    snaps: dict[str, dict] = {}
    for raw_dir in dirs:                           # gleicher Coin mehrfach: neuester Stand gewinnt
        for f in sorted(raw_dir.glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            if d["mint"] not in snaps or d["as_of"] > snaps[d["mint"]]["as_of"]:
                snaps[d["mint"]] = d
    return snaps


SITE_URL = "https://deadcoinpulse.com/"


def build(out: Path, scan_dirs: list[Path], preview: bool, feed_dir: Path | None = None,
          muted_file: Path = HERE / "muted.json", cards_dir: Path | None = None, site_url: str = SITE_URL) -> None:
    """Baut die Seite.

    scan_dirs: letzter Scan (Zaehler, Datenstand, Daten fuer die Abfrage).
    feed_dir:  gesammelte Feed-Snapshots der letzten Tage (update_feed.py). Ohne feed_dir kommt der Feed aus dem Scan.
    """
    muted = json.loads(muted_file.read_text(encoding="utf-8")) if muted_file.exists() else {}
    scan = _load(scan_dirs)
    counts, times, by_status = {}, [], {}
    for d in scan.values():
        r = classify(snapshot_from_json(d))
        counts[r.status] = counts.get(r.status, 0) + 1
        times.append(d["as_of"])
        by_status.setdefault(r.status, []).append(d)
    feed_src = _load([feed_dir]) if feed_dir else scan
    feed = [d for d in feed_src.values()
            if not is_muted(d, muted) and classify(snapshot_from_json(d)).status in FEED_STATUSES]
    # Daten fuer die Abfrage: in der Vorschau eine Auswahl, live alle Coins des letzten Scans (Rueckfall,
    # falls der Live-Abruf im Browser scheitert)
    if preview:
        known = {d["mint"]: d for d in feed}
        for st in sorted(by_status):
            if st not in FEED_STATUSES:
                for d in sorted(by_status[st], key=lambda x: -(x.get("volume_24h") or 0))[:2]:
                    known[d["mint"]] = d
        demo = list(known.values())
    else:
        demo = list(scan.values())
    if cards_dir:   # SVG-Karten fuer den Feed; der Workflow macht daraus PNGs zum Posten
        cards_dir.mkdir(parents=True, exist_ok=True)
        for d in feed:
            s = snapshot_from_json(d)
            (cards_dir / f"{d['mint']}.svg").write_text(render_card(classify(s), when_dt=s.as_of), encoding="utf-8")
    html = (HERE / "web" / "template.html").read_text(encoding="utf-8")
    js = (HERE / "web" / "tracker.js").read_text(encoding="utf-8")
    data = {
        "cards": bool(cards_dir),
        "live": not preview,
        "as_of": max(times) if times else None,
        "from": min(times) if times else None,
        "scanned": sum(counts.values()),
        "counts": counts,
        "muted": len(muted),
        "mute": {"mints": [k for k in muted if ":" not in k],
                 "symbols": [k[7:] for k in muted if k.startswith("symbol:")],
                 "names": [k[5:] for k in muted if k.startswith("name:")]},
        "feed": feed,
        "demo": demo,
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = html.replace("/*TRACKER_JS*/", js).replace('"__DATA__"', payload).replace("__SITE_URL__", site_url)
    if not preview:   # the search hint is only for the Claude preview
        html = re.sub(r'<meta name="claude:search"[^>]*>\n?', "", html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"{out}: {len(feed)} im Feed, {sum(counts.values())} Coins im Scan, {len(muted)} stummgeschaltet, "
          f"{len(demo)} fuer die Abfrage, Status {counts}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Baut die Feed-Seite als eine HTML-Datei.")
    ap.add_argument("out")
    ap.add_argument("scan_dirs", nargs="+", help="Raw-Ordner des letzten Scans")
    ap.add_argument("--feed-dir", help="gesammelte Feed-Snapshots (update_feed.py)")
    ap.add_argument("--preview", action="store_true", help="Vorschau ohne Live-Abruf")
    ap.add_argument("--site-url", default=SITE_URL, help="public address of the site, ending with /")
    ap.add_argument("--cards-dir", help="hier SVG-Karten fuer jeden Feed-Coin ablegen (Seite verlinkt cards/<mint>.png)")
    a = ap.parse_args()
    build(Path(a.out), [Path(x) for x in a.scan_dirs], a.preview, Path(a.feed_dir) if a.feed_dir else None,
          cards_dir=Path(a.cards_dir) if a.cards_dir else None, site_url=a.site_url)
