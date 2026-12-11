"""Resurrection Tracker - Prototyp.

Befehle:
  python scan.py test               20 Testfaelle aus testset.json pruefen -> out/testreport.md
  python scan.py check <ADRESSE>    einen Coin pruefen, Karte nach out/cards/
  python scan.py trending           alte Coins in den aktuellen Solana-Trending-Pools suchen -> out/trending.md
  python scan.py offline            Testfaelle aus gespeicherten Rohdaten neu bewerten (kein Netz)

Unter Windows statt "python" ggf. "py" verwenden. Nur Python 3.10+ noetig, keine Zusatzpakete.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from card import render_card, usd
from classify import Params, Result, classify
from gecko import Gecko, build_snapshot, old_tokens_in_trending, snapshot_from_json, snapshot_to_json

HERE = Path(__file__).resolve().parent


def out_dir(args) -> Path:
    p = Path(args.out).resolve()
    for sub in ("cards", "raw", "cache"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p


def save_card(out: Path, r: Result) -> Path:
    safe = "".join(ch for ch in (r.symbol or r.mint[:8]) if ch.isalnum() or ch in "-_") or r.mint[:8]
    path = out / "cards" / f"{safe}_{r.mint[:6]}.svg"
    path.write_text(render_card(r), encoding="utf-8")
    return path


def row(r: Result) -> str:
    ev = r.last_event
    ev_txt = f"{ev.day} ({usd(ev.volume_usd)} nach {ev.dead_streak_days} toten Tagen)" if ev else "-"
    base = "-" if r.baseline_usd is None else usd(r.baseline_usd)
    return (f"| {r.symbol} | **{r.status}** | {r.age_days if r.age_days is not None else '-'} | {base} | "
            f"{usd(r.volume_24h)} | {r.multiple if r.multiple is not None else '-'}x | {usd(r.liquidity_usd)} | "
            f"{r.dead_streak_days if r.dead_streak_days else '-'} | {ev_txt} |")


HEADER = ("| Coin | Status | Alter (Tage) | Basis/Tag | Vol. 24h | Faktor | Liquiditaet | Tage tot | letzte Auferstehung |\n"
          "|---|---|---|---|---|---|---|---|---|")


def run_cases(out: Path, snapshots: dict[str, object], cases: list[dict], p: Params) -> None:
    results, lines, hits = [], [], 0
    groups: dict[str, list[str]] = {}
    for c in cases:
        s = snapshots.get(c["mint"])
        if s is None:
            continue
        r = classify(s, p)
        ok = r.status in c["accept"]
        hits += ok
        results.append({"case": c, "ok": ok, "result": r.to_dict()})
        groups.setdefault(c["group"], []).append(
            row(r) + (" ✅" if ok else f" ❌ erwartet: {'/'.join(c['accept'])}"))
        if r.status in ("RESURRECTED", "COMEBACK", "TWITCHING", "BURIED"):
            save_card(out, r)
        flags = "; ".join(r.flags) if r.flags else ""
        lines.append(f"- **{r.symbol}** ({c['mint']}): {r.status} - {'; '.join(r.reasons)}"
                     + (f" - Hinweise: {flags}" if flags else "") + f" - Erwartung: {c['why']}")
    md = [f"# Testbericht Resurrection Tracker\n",
          f"Treffer: **{hits} von {len(results)}** Faellen entsprechen der Erwartung.\n",
          f"Schwellen: {json.dumps(p.__dict__)}\n"]
    head, sep = HEADER.split("\n")
    for g, rows in groups.items():
        md += [f"\n## {g}\n", head + " Ergebnis |", sep + "---|"]
        md += rows
    md += ["\n## Begruendungen\n"] + lines
    (out / "testreport.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out / "testreport.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{hits}/{len(results)} Faelle wie erwartet. Bericht: {out / 'testreport.md'}")


def cmd_test(args) -> None:
    out = out_dir(args)
    cases = json.loads((HERE / "testset.json").read_text(encoding="utf-8"))["cases"]
    g = Gecko(out / "cache")
    snaps = {}
    for i, c in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {c['symbol']} ...", flush=True)
        try:
            s = build_snapshot(g, c["mint"], skip_young_days=args.skip_young)
        except Exception as e:  # Netzfehler sollen den Lauf nicht abbrechen
            print(f"  Fehler: {e}")
            continue
        snaps[c["mint"]] = s
        (out / "raw" / f"{c['mint']}.json").write_text(json.dumps(snapshot_to_json(s)), encoding="utf-8")
    print(f"{g.calls} Abrufe bei GeckoTerminal.")
    run_cases(out, snaps, cases, Params())


def cmd_offline(args) -> None:
    out = out_dir(args)
    cases = json.loads((HERE / "testset.json").read_text(encoding="utf-8"))["cases"]
    snaps = {}
    for c in cases:
        f = out / "raw" / f"{c['mint']}.json"
        if f.exists():
            snaps[c["mint"]] = snapshot_from_json(json.loads(f.read_text(encoding="utf-8")))
    overrides = json.loads(args.params) if args.params else {}
    run_cases(out, snaps, cases, Params(**overrides))


def cmd_check(args) -> None:
    out = out_dir(args)
    g = Gecko(out / "cache")
    s = build_snapshot(g, args.mint)
    (out / "raw" / f"{args.mint}.json").write_text(json.dumps(snapshot_to_json(s)), encoding="utf-8")
    r = classify(s)
    print(HEADER)
    print(row(r))
    print("Begruendung:", "; ".join(r.reasons))
    if r.flags:
        print("Hinweise:", "; ".join(r.flags))
    print("Karte:", save_card(out, r))


def cmd_trending(args) -> None:
    out = out_dir(args)
    g = Gecko(out / "cache")
    durations = tuple(x for x in args.durations.split(",") if x)
    cands = old_tokens_in_trending(g, pages=args.pages, min_age_days=args.min_pool_age, durations=durations)
    print(f"{len(cands)} Coins in den Trending-Pools gefunden (Pool-Mindestalter {args.min_pool_age} Tage).")
    found = []
    for c in cands:
        try:
            s = build_snapshot(g, c["mint"])
        except Exception as e:
            print(f"  {c['symbol']}: Fehler {e}")
            continue
        (out / "raw" / f"{c['mint']}.json").write_text(json.dumps(snapshot_to_json(s)), encoding="utf-8")
        r = classify(s)
        found.append(r)
        print(f"  {r.symbol:<12} {r.status}", flush=True)
        if r.status in ("RESURRECTED", "COMEBACK", "TWITCHING"):
            save_card(out, r)
    order = {"RESURRECTED": 0, "COMEBACK": 1, "TWITCHING": 2, "ALIVE": 3, "COMA": 4, "BURIED": 5, "NEW": 6, "UNKNOWN": 7}
    found.sort(key=lambda r: (order.get(r.status, 9), -(r.volume_24h or 0)))
    md = ["# Alte Coins in den Solana-Trending-Pools\n", HEADER] + [row(r) for r in found]
    md += ["\n## Begruendungen\n"] + [
        f"- **{r.symbol}** ({r.mint}): {r.status} - {'; '.join(r.reasons)}"
        + (f" - Hinweise: {'; '.join(r.flags)}" if r.flags else "") for r in found]
    (out / "trending.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out / "trending.json").write_text(json.dumps([r.to_dict() for r in found], indent=2, ensure_ascii=False),
                                       encoding="utf-8")
    print(f"{g.calls} Abrufe. Liste: {out / 'trending.md'}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Resurrection Tracker - Prototyp")
    ap.add_argument("--out", default=str(HERE / "out"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("test")
    o = sub.add_parser("offline")
    o.add_argument("--params", help='JSON mit Schwellen, z. B. {"dead_volume_usd": 2000}')
    c = sub.add_parser("check")
    c.add_argument("mint")
    t = sub.add_parser("trending")
    t.add_argument("--pages", type=int, default=3)
    t.add_argument("--min-pool-age", type=int, default=30,
                   help="nur Trending-Pools ab diesem Alter; 0 = alle (findet auch alte Coins mit neuem Pool)")
    t.add_argument("--skip-young", type=int, default=None,
                   help="Tokens juenger als N Tage ohne Tageshistorie (spart Abrufe)")
    t.add_argument("--durations", default="24h", help="Trending-Zeitraeume, z. B. 24h,6h")
    args = ap.parse_args(argv)
    {"test": cmd_test, "offline": cmd_offline, "check": cmd_check, "trending": cmd_trending}[args.cmd](args)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("Bitte Python 3.10 oder neuer verwenden.")
    main()
