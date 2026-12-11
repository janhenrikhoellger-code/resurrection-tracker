"""Ende-zu-Ende-Test ohne Netz: gefaelschte GeckoTerminal-Antworten im Format der API-Doku."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import scan
from gecko import build_snapshot, old_tokens_in_trending
from gecko import snapshot_to_json as gecko_json
from classify import classify

MINT = "PunchMint111111111111111111111111111111pump"
POOL_A, POOL_B = "PoolA1111", "PoolB2222"


def iso(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def pool(addr, created_days_ago, vol24, reserve, base=MINT, buyers=900):
    return {"id": f"solana_{addr}", "type": "pool", "attributes": {
        "address": addr, "name": "PUNCH / SOL", "pool_created_at": iso(created_days_ago),
        "reserve_in_usd": str(reserve), "volume_usd": {"h24": str(vol24)},
        "price_change_percentage": {"h24": "830.5"},
        "transactions": {"h24": {"buys": 5000, "sells": 4000, "buyers": buyers, "sellers": 700}}},
        "relationships": {"base_token": {"data": {"id": f"solana_{base}", "type": "token"}},
                          "dex": {"data": {"id": "pumpswap", "type": "dex"}}}}


def ohlcv(days_back_to_vol):
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = []
    for d, v in sorted(days_back_to_vol.items()):
        ts = int((now - timedelta(days=d)).timestamp())
        rows.append([ts, 1, 1, 1, 1, v])
    rows.sort(key=lambda r: -r[0])  # neueste zuerst, wie die API
    return {"data": {"attributes": {"ohlcv_list": rows}}}


class FakeGecko:
    calls = 0

    def token_pools(self, mint):
        if mint != MINT:
            return {"data": []}
        return {"data": [pool(POOL_A, 300, 9_000_000, 400_000), pool(POOL_B, 300, 2_000_000, 30_000),
                         pool("PoolQuote", 10, 5_000, 1_000, base="OtherMint")],
                "included": [{"id": f"solana_{MINT}", "type": "token",
                              "attributes": {"symbol": "Punch", "name": "パンチ"}}]}

    def ohlcv_day(self, addr, limit=1000):
        vols = {d: 150 for d in range(2, 200)}
        vols[0] = 99_999_999   # angefangener Tag, muss ignoriert werden
        vols[1] = 400_000 if addr == POOL_A else 50_000
        return ohlcv(vols)

    def trending(self, page=1, duration="24h"):
        if page > 1:
            return {"data": []}
        return {"data": [pool(POOL_A, 300, 9_000_000, 400_000), pool("NewPool", 2, 1_000_000, 50_000, base="NewMint")],
                "included": [{"id": f"solana_{MINT}", "attributes": {"symbol": "Punch"}},
                             {"id": "solana_NewMint", "attributes": {"symbol": "NEW"}}]}


class PipelineTests(unittest.TestCase):
    def test_snapshot_parsing(self):
        s = build_snapshot(FakeGecko(), MINT)
        self.assertEqual(s.symbol, "Punch")
        self.assertAlmostEqual(s.volume_24h, 11_000_000)
        self.assertAlmostEqual(s.liquidity_usd, 430_000)
        self.assertEqual(s.buyers_24h, 1800)
        self.assertGreater((datetime.now(timezone.utc) - s.created).days, 299)
        today = datetime.now(timezone.utc).date()
        self.assertNotIn(today, s.daily)                       # angefangener Tag raus
        self.assertEqual(s.daily[today - timedelta(days=1)], 450_000)  # beide Pools summiert
        self.assertEqual(s.daily[today - timedelta(days=5)], 300)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")

    def test_unknown_token(self):
        s = build_snapshot(FakeGecko(), "Nope")
        self.assertEqual(classify(s).status, "UNKNOWN")

    def test_trending_filters_young_pools(self):
        c = old_tokens_in_trending(FakeGecko(), pages=2)
        self.assertEqual([x["mint"] for x in c], [MINT])

    def test_trending_all_ages_and_skip_list(self):
        g = FakeGecko()
        orig = g.trending
        def tr(page=1, duration="24h"):
            b = orig(page, duration)
            if b["data"]:
                b["data"].append(pool("SolPool", 900, 5_000_000, 9_000_000,
                                      base="So11111111111111111111111111111111111111112"))
            return b
        g.trending = tr
        c = old_tokens_in_trending(g, pages=2, min_age_days=0, durations=("24h", "6h"))
        self.assertEqual(sorted(x["mint"] for x in c), sorted([MINT, "NewMint"]))   # kein wSOL, keine Doppelten

    def test_young_token_skips_history(self):
        class Young(FakeGecko):
            def token_pools(self, mint):
                return {"data": [pool("Y1", 5, 300_000, 80_000, base="YMint")],
                        "included": [{"id": "solana_YMint", "attributes": {"symbol": "YNG"}}]}
            def ohlcv_day(self, addr, limit=1000):
                raise AssertionError("darf nicht abgerufen werden")
        s = build_snapshot(Young(), "YMint", skip_young_days=30)
        self.assertEqual(classify(s).status, "NEW")
        self.assertFalse(any(p["loaded"] for p in s.pools))

    def test_trending_command_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            orig = scan.Gecko
            scan.Gecko = lambda cache: FakeGecko()
            try:
                scan.main(["--out", td, "trending", "--pages", "1", "--min-pool-age", "0", "--skip-young", "30"])
            finally:
                scan.Gecko = orig
            raw = sorted(p.name for p in (Path(td) / "raw").glob("*.json"))
            self.assertEqual(len(raw), 2)   # auch NewMint (bei FakeGecko ohne Pools -> UNKNOWN) wird gespeichert
            self.assertIn("Punch", (Path(td) / "trending.md").read_text(encoding="utf-8"))

    def test_feed_keeps_events_and_expires(self):
        import update_feed
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "scan").mkdir()
            s = build_snapshot(FakeGecko(), MINT)
            (td / "scan" / f"{MINT}.json").write_text(json.dumps(gecko_json(s)), encoding="utf-8")
            muted = td / "muted.json"
            muted.write_text("{}", encoding="utf-8")
            res = update_feed.update(td / "data" / "feed", td / "scan", 14, muted_file=muted)
            self.assertEqual(res["added"], ["Punch"])
            # naechster Scan ohne den Coin: Karte bleibt
            (td / "scan2").mkdir()
            res = update_feed.update(td / "data" / "feed", td / "scan2", 14, muted_file=muted)
            self.assertEqual(len(list((td / "data" / "feed").glob("*.json"))), 1)
            # 15 Tage spaeter: weg
            res = update_feed.update(td / "data" / "feed", td / "scan2", 14, muted_file=muted,
                                     now=datetime.now(timezone.utc) + timedelta(days=15))
            self.assertEqual(res["removed"], ["Punch"])
            # stummgeschaltet: kommt gar nicht erst rein
            muted.write_text(json.dumps({MINT: "Test"}), encoding="utf-8")
            res = update_feed.update(td / "data" / "feed", td / "scan", 14, muted_file=muted)
            self.assertEqual(res["added"], [])
            self.assertEqual(len((td / "data" / "log.jsonl").read_text(encoding="utf-8").splitlines()), 1)

    def test_run_cases_writes_report(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            (out / "cards").mkdir()
            s = build_snapshot(FakeGecko(), MINT)
            cases = [{"group": "A", "symbol": "Punch", "mint": MINT, "accept": ["RESURRECTED"], "why": "Test"}]
            scan.run_cases(out, {MINT: s}, cases, scan.Params())
            md = (out / "testreport.md").read_text(encoding="utf-8")
            self.assertIn("Treffer: **1 von 1**", md)
            self.assertTrue(list((out / "cards").glob("*.svg")))
            data = json.loads((out / "testreport.json").read_text(encoding="utf-8"))
            self.assertTrue(data[0]["ok"])


if __name__ == "__main__":
    unittest.main()
