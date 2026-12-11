"""Kleiner Client fuer die kostenlose GeckoTerminal-API (ohne Key) plus Snapshot-Aufbau.

Nur Python-Standardbibliothek. Haelt das oeffentliche Limit ein (ca. 30 Abrufe/Minute),
wartet bei 429 und speichert Antworten zwischen, damit Wiederholungen nichts kosten.
GeckoTerminal bittet um Quellenangabe: Karten und Seite nennen "Data: GeckoTerminal".
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

from classify import Snapshot

BASE = "https://api.geckoterminal.com/api/v2"
NETWORK = "solana"


def _f(x) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


class Gecko:
    def __init__(self, cache_dir: Path, min_interval: float = 12.0, verbose: bool = True):
        # gemessen am 11.12.2026: bei 6,5 s Abstand kam nach 3-4 Abrufen schon 429 (60 s Strafe),
        # 12 s Abstand ist im Mittel schneller als Strafpausen
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self.verbose = verbose
        self._last = 0.0
        self.calls = 0

    def get(self, path: str, params: dict | None = None, ttl: float = 600) -> dict | None:
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        key = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")
        if key.exists():
            cached = json.loads(key.read_text(encoding="utf-8"))
            if time.time() - cached["fetched_at"] < ttl:
                return cached["body"]
        for attempt in range(5):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            req = urllib.request.Request(url, headers={
                "Accept": "application/json;version=20230302",
                "User-Agent": "resurrection-tracker-prototype/0.1",
            })
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.calls += 1
                key.write_text(json.dumps({"fetched_at": time.time(), "url": url, "body": body}), encoding="utf-8")
                return body
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code == 429:
                    if self.verbose:
                        print("  Limit erreicht, warte 60 s ...")
                    time.sleep(60)
                    continue
                if 500 <= e.code < 600:
                    time.sleep(5 * (attempt + 1))
                    continue
                raise
            except urllib.error.URLError:
                time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"GeckoTerminal nicht erreichbar: {url}")

    # --- Endpunkte -------------------------------------------------------
    def token_pools(self, mint: str) -> dict | None:
        return self.get(f"/networks/{NETWORK}/tokens/{mint}/pools", {"page": 1, "include": "base_token,dex"}, ttl=600)

    def ohlcv_day(self, pool: str, limit: int = 1000) -> dict | None:
        return self.get(f"/networks/{NETWORK}/pools/{pool}/ohlcv/day",
                        {"aggregate": 1, "limit": limit, "currency": "usd", "token": "base"}, ttl=3600)

    def trending(self, page: int = 1, duration: str = "24h") -> dict | None:
        return self.get(f"/networks/{NETWORK}/trending_pools",
                        {"page": page, "include": "base_token", "duration": duration}, ttl=600)


def build_snapshot(g: Gecko, mint: str, max_pools: int = 3, skip_young_days: int | None = None) -> Snapshot:
    """Fasst alle Pools, in denen `mint` der Basis-Token ist, zu einem Snapshot zusammen.

    skip_young_days: Tokens, die juenger sind, bekommen keine Tageshistorie (spart Abrufe, sie sind ohnehin NEW).
    """
    now = datetime.now(timezone.utc)
    s = Snapshot(mint=mint, as_of=now)
    body = g.token_pools(mint)
    if not body or not body.get("data"):
        s.notes.append("keine Pools bei GeckoTerminal gefunden")
        return s
    token_id = f"{NETWORK}_{mint}"
    for inc in body.get("included", []):
        if inc.get("id") == token_id:
            s.symbol = inc["attributes"].get("symbol") or ""
            s.name = inc["attributes"].get("name") or ""
    pools = [p for p in body["data"]
             if p.get("relationships", {}).get("base_token", {}).get("data", {}).get("id") == token_id]
    if not pools:
        s.notes.append("Token ist in keinem Pool der Basis-Token")
        return s
    if len(body["data"]) >= 20:
        s.notes.append("Seite 1 mit 20 Pools voll, weitere Pools nicht ausgewertet")

    created = [_ts(p["attributes"].get("pool_created_at")) for p in pools]
    created = [c for c in created if c]
    s.created = min(created) if created else None
    s.volume_24h = sum(_f(p["attributes"].get("volume_usd", {}).get("h24")) or 0.0 for p in pools)
    s.liquidity_usd = sum(_f(p["attributes"].get("reserve_in_usd")) or 0.0 for p in pools)
    buyers = [p["attributes"].get("transactions", {}).get("h24", {}).get("buyers") for p in pools]
    buyers = [b for b in buyers if isinstance(b, int)]
    s.buyers_24h = sum(buyers) if buyers else None
    top = max(pools, key=lambda p: _f(p["attributes"].get("volume_usd", {}).get("h24")) or 0.0)
    s.price_change_24h = _f(top["attributes"].get("price_change_percentage", {}).get("h24"))

    # Tageshistorie: Pool mit dem meisten Volumen, dem aeltesten Pool, dann nach Liquiditaet
    by_vol = sorted(pools, key=lambda p: _f(p["attributes"].get("volume_usd", {}).get("h24")) or 0.0, reverse=True)
    by_liq = sorted(pools, key=lambda p: _f(p["attributes"].get("reserve_in_usd")) or 0.0, reverse=True)
    by_age = sorted(pools, key=lambda p: p["attributes"].get("pool_created_at") or "9999")
    chosen: list[str] = []
    for p in by_vol[:1] + by_age[:1] + by_liq[:2] + by_vol[1:2]:
        a = p["attributes"]["address"]
        if a not in chosen:
            chosen.append(a)
    chosen = chosen[:max_pools]
    if skip_young_days is not None and s.created and (now - s.created).days < skip_young_days:
        chosen = []
        s.notes.append(f"juenger als {skip_young_days} Tage, Tageshistorie nicht geladen")
    for p in pools:
        a = p["attributes"]
        s.pools.append({"address": a["address"],
                        "dex": p.get("relationships", {}).get("dex", {}).get("data", {}).get("id", ""),
                        "created": a.get("pool_created_at"), "vol24": _f(a.get("volume_usd", {}).get("h24")),
                        "reserve": _f(a.get("reserve_in_usd")), "loaded": a["address"] in chosen})
    if chosen and len(pools) > len(chosen):
        s.notes.append(f"Tageshistorie aus {len(chosen)} von {len(pools)} Pools")
    today = now.date()
    meta = {x["address"]: x for x in s.pools}
    for addr in chosen:
        o = g.ohlcv_day(addr)
        rows = (o or {}).get("data", {}).get("attributes", {}).get("ohlcv_list", []) if o else []
        if rows:
            first = min(int(row[0]) for row in rows)
            meta[addr]["first_candle"] = datetime.fromtimestamp(first, tz=timezone.utc).date().isoformat()
        for row in rows:
            d = datetime.fromtimestamp(int(row[0]), tz=timezone.utc).date()
            if d >= today:   # angefangener Tag zaehlt nicht
                continue
            s.daily[d] = s.daily.get(d, 0.0) + (_f(row[5]) or 0.0)
        if len(rows) >= 1000:
            s.notes.append("Historie auf 1000 Tage gekappt")
    return s


def snapshot_to_json(s: Snapshot) -> dict:
    return {
        "mint": s.mint, "symbol": s.symbol, "name": s.name,
        "created": s.created.isoformat() if s.created else None,
        "daily": {d.isoformat(): v for d, v in sorted(s.daily.items())},
        "volume_24h": s.volume_24h, "liquidity_usd": s.liquidity_usd, "buyers_24h": s.buyers_24h,
        "price_change_24h": s.price_change_24h, "as_of": s.as_of.isoformat(), "notes": s.notes,
        "pools": s.pools,
    }


def snapshot_from_json(d: dict) -> Snapshot:
    return Snapshot(
        mint=d["mint"], symbol=d.get("symbol", ""), name=d.get("name", ""),
        created=_ts(d.get("created")),
        daily={date.fromisoformat(k): float(v) for k, v in d.get("daily", {}).items()},
        volume_24h=d.get("volume_24h"), liquidity_usd=d.get("liquidity_usd"), buyers_24h=d.get("buyers_24h"),
        price_change_24h=d.get("price_change_24h"), as_of=_ts(d["as_of"]), notes=list(d.get("notes", [])),
        pools=list(d.get("pools", [])),
    )


# Basis-Tokens, die nie ein Memecoin-Kandidat sind (wSOL, USDC, USDT)
SKIP_MINTS = {
    "So11111111111111111111111111111111111111112",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}


def old_tokens_in_trending(g: Gecko, pages: int = 3, min_age_days: int = 30,
                           durations: tuple[str, ...] = ("24h",)) -> list[dict]:
    """Kandidaten fuer den Feed: Basis-Tokens aus den Trending-Pools, deren Pool mindestens min_age_days alt ist.

    min_age_days=0 nimmt alle Tokens. Das ist noetig, weil alte Coins oft ueber einen NEUEN Pool wieder auftauchen.
    """
    now = datetime.now(timezone.utc)
    seen: dict[str, dict] = {}
    for duration in durations:
        for page in range(1, pages + 1):
            body = g.trending(page, duration)
            if not body:
                break
            symbols = {inc["id"]: inc["attributes"].get("symbol") for inc in body.get("included", [])}
            for p in body.get("data", []):
                tid = p.get("relationships", {}).get("base_token", {}).get("data", {}).get("id", "")
                mint = tid.split("_", 1)[1] if "_" in tid else ""
                created = _ts(p["attributes"].get("pool_created_at"))
                if not mint or not created or mint in seen or mint in SKIP_MINTS:
                    continue
                age = (now - created).days
                if age >= min_age_days:
                    seen[mint] = {"mint": mint, "symbol": symbols.get(tid, ""), "pool_age_days": age,
                                  "pool": p["attributes"]["address"]}
    return list(seen.values())
