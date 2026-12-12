"""Posts new catches (RESURRECTED, COMEBACK) to the Telegram channel, one message per coin, with its card.

    python announce.py data/feed public/cards [--state data/announced.json] [--dry-run]

- Needs the bot token in TELEGRAM_BOT_TOKEN. Without it nothing is sent (the run still succeeds).
- Channel: TELEGRAM_CHAT (default @deadcoinpulse). The bot must be an admin of the channel with "Post messages".
- Every coin is announced only once (state file). Snapshots older than --max-age-hours are not announced,
  so turning the bot on later does not dump a backlog into the channel.
- Muted coins (muted.json) are never announced. At most --max-posts messages per run.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from classify import classify
from gecko import snapshot_from_json

HERE = Path(__file__).resolve().parent
SITE_URL = "https://janhenrikhoellger-code.github.io/resurrection-tracker/"
ANNOUNCE = ("RESURRECTED", "COMEBACK")


def money(x: float | None) -> str:
    if x is None:
        return "?"
    if x >= 1_000_000:
        return f"${x / 1_000_000:.1f}M"
    if x >= 1_000:
        return f"${x / 1_000:.0f}K"
    return f"${x:.0f}"


def caption(r, d: dict, site_url: str = SITE_URL) -> str:
    sym = f"${r.symbol}" if r.symbol else d["mint"][:6]
    if r.status == "RESURRECTED":
        ds = r.dead_streak_days
        dead = f"{ds}+ days" if r.dead_streak_capped else f"{ds} days"
        head = f"BACK FROM THE DEAD: {sym}"
        line = f"dead for {dead}, then {money(r.volume_24h)} volume in 24h"
    else:
        head = f"COMEBACK: {sym}"
        line = f"weak for weeks (~{money(r.baseline_usd)}/day), now {money(r.volume_24h)} in 24h"
    if r.multiple:
        line += f" ({r.multiple:,.0f}x its normal)"
    parts = [head, line, f"liquidity {money(r.liquidity_usd)}"
             + (f" · {d['buyers_24h']:,} buyers in 24h" if d.get("buyers_24h") else "")]
    for w in r.warnings:
        parts.append(f"warning: {w}")
    parts += ["", f"CA: {d['mint']}", f"chart: https://www.geckoterminal.com/solana/tokens/{d['mint']}",
              f"feed: {site_url}", "", "on-chain volume only. not a call, not financial advice."]
    return "\n".join(parts)


def send_photo(token: str, chat: str, photo: Path, text: str) -> dict:
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in (("chat_id", chat), ("caption", text)):
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{photo.name}\"\r\n"
             "Content-Type: image/png\r\n\r\n").encode() + photo.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def send_text(token: str, chat: str, text: str) -> dict:
    data = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def pending(feed_dir: Path, state: dict, muted: dict, now: datetime, max_age: timedelta) -> list[tuple]:
    out = []
    for f in sorted(feed_dir.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["mint"] in state or d["mint"] in muted:
            continue
        as_of = datetime.fromisoformat(d["as_of"].replace("Z", "+00:00"))
        if now - as_of > max_age:
            continue
        r = classify(snapshot_from_json(d))
        if r.status in ANNOUNCE:
            out.append((as_of, r, d))
    return sorted(out, key=lambda x: x[0])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed_dir")
    ap.add_argument("cards_dir")
    ap.add_argument("--state", default="data/announced.json")
    ap.add_argument("--max-age-hours", type=float, default=6)
    ap.add_argument("--max-posts", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT", "@deadcoinpulse").strip()
    state_file = Path(a.state)
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    muted_file = HERE / "muted.json"
    muted = json.loads(muted_file.read_text(encoding="utf-8")) if muted_file.exists() else {}
    now = datetime.now(timezone.utc)
    todo = pending(Path(a.feed_dir), state, muted, now, timedelta(hours=a.max_age_hours))
    print(f"telegram: {len(todo)} new catch(es)")
    if not todo:
        return 0
    if not token and not a.dry_run:
        print("telegram: no TELEGRAM_BOT_TOKEN, nothing sent")
        return 0
    sent = 0
    for _, r, d in todo[: a.max_posts]:
        text = caption(r, d)
        card = Path(a.cards_dir) / f"{d['mint']}.png"
        if a.dry_run:
            print(f"--- {r.symbol} (card {'ok' if card.exists() else 'missing'})\n{text}")
            continue
        try:
            res = send_photo(token, chat, card, text) if card.exists() else send_text(token, chat, text)
        except Exception as e:  # never print the request URL, it contains the token
            print(f"telegram: sending {r.symbol} failed ({type(e).__name__})")
            continue
        if res.get("ok"):
            state[d["mint"]] = {"symbol": r.symbol, "status": r.status, "at": now.isoformat(timespec="seconds"),
                                "message_id": res["result"]["message_id"]}
            sent += 1
        else:
            print(f"telegram: {r.symbol} rejected: {res.get('description', '?')}")
    if sent:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(f"telegram: sent {sent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
