"""Prueft, dass web/tracker.js exakt dasselbe ergibt wie classify.py (echte Rohdaten + Testfaelle).
Aufruf: python test_parity.py <ordner-mit-raw-json> ; braucht Node.js."""
import json
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

from classify import classify
from gecko import snapshot_from_json, snapshot_to_json
import test_classify as tc

HERE = Path(__file__).resolve().parent
NODE = """
const T = require(process.argv[2]);
const snaps = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));
const out = snaps.map(d => { const r = T.classify(T.snapshotFromJson(d));
  return {status: r.status, baseline: r.baseline_usd, multiple: r.multiple, streak: r.dead_streak_days,
          capped: r.dead_streak_capped, events: r.events.map(e => T.isoDay(e.day)), warnings: r.warnings}; });
console.log(JSON.stringify(out));
"""


def synthetic():
    # dieselben Reihen wie in den Unit-Tests
    S = tc.snap
    return [S(200, lambda i: 200, vol24=80_000, liq=40_000), S(120, lambda i: 30_000 if i == 1 else 100, vol24=60_000),
              S(400, lambda i: 50_000, vol24=60_000), S(90, lambda i: 50 if i < 60 else 20_000, vol24=120),
              S(3, lambda i: 2_000_000, vol24=5_000_000), S(300, lambda i: 3_000, vol24=150_000),
              S(200, lambda i: 200_000 if 20 <= i <= 25 else 5_000, vol24=4_000),
              S(150, lambda i: 80_000 if i == 4 else (30_000 if i < 4 else 200), vol24=25_000),
              S(150, lambda i: 80_000 if i == 20 else (30_000 if i < 20 else 200), vol24=25_000),
              S(200, lambda i: 100, vol24=20_000, liq=1_500), S(200, lambda i: 100, vol24=500_000, liq=6_000, buyers=12),
              S(185, lambda i: 0, vol24=1_625, liq=4_118, buyers=28)]


def main(raw_dir: str) -> int:
    snaps = [snapshot_from_json(json.loads(f.read_text(encoding="utf-8"))) for f in sorted(Path(raw_dir).glob("*.json"))]
    snaps += synthetic()
    py = []
    for s in snaps:
        r = classify(s)
        py.append({"status": r.status, "baseline": r.baseline_usd, "multiple": r.multiple, "streak": r.dead_streak_days,
                   "capped": r.dead_streak_capped, "events": [e.day.isoformat() for e in r.events], "warnings": r.warnings})
    with tempfile.TemporaryDirectory() as td:
        sj = Path(td) / "snaps.json"
        sj.write_text(json.dumps([snapshot_to_json(s) for s in snaps]), encoding="utf-8")
        js_file = Path(td) / "run.js"
        js_file.write_text(NODE, encoding="utf-8")
        out = subprocess.run(["node", str(js_file), str(HERE / "web" / "tracker.js"), str(sj)],
                             capture_output=True, text=True, check=True).stdout
    js = json.loads(out)
    bad = 0
    for s, a, b in zip(snaps, py, js):
        same = (a["status"] == b["status"] and a["streak"] == b["streak"] and a["capped"] == b["capped"]
                and a["events"] == b["events"] and a["warnings"] == b["warnings"]
                and ((a["baseline"] is None and b["baseline"] is None) or abs((a["baseline"] or 0) - (b["baseline"] or 0)) < 1e-6)
                and abs((a["multiple"] or 0) - (b["multiple"] or 0)) < 0.051)
        if not same:
            bad += 1
            print("ABWEICHUNG", s.symbol or s.mint[:8], a, b)
    print(f"{len(snaps) - bad}/{len(snaps)} identisch")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1]) else 0)
