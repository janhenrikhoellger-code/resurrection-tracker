"""Tests mit kuenstlichen Volumenreihen: python -m unittest test_classify -v"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from card import render_card
from classify import Params, Snapshot, classify, dead_streak, find_events
from gecko import snapshot_from_json, snapshot_to_json

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def snap(age_days, daily_fn, vol24, liq=50_000.0, buyers=500, mint="Mint111"):
    created = NOW - timedelta(days=age_days)
    daily = {}
    for i in range(1, age_days + 1):
        d = TODAY - timedelta(days=i)
        if d >= created.date():
            daily[d] = float(daily_fn(i))
    return Snapshot(mint=mint, symbol="TEST", created=created, daily=daily, volume_24h=vol24,
                    liquidity_usd=liq, buyers_24h=buyers, as_of=NOW)


class StatusTests(unittest.TestCase):
    def test_resurrected_now(self):
        s = snap(200, lambda i: 200, vol24=80_000, liq=40_000)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertGreaterEqual(r.dead_streak_days, 190)
        self.assertEqual(r.multiple, 400.0)

    def test_resurrected_with_ramp_yesterday(self):
        # gestern schon 30k (Anlauf), Basis davor tot -> trotzdem Auferstehung
        s = snap(120, lambda i: 30_000 if i == 1 else 100, vol24=60_000)
        self.assertEqual(classify(s).status, "RESURRECTED")

    def test_alive_old_coin(self):
        s = snap(400, lambda i: 50_000, vol24=60_000)
        self.assertEqual(classify(s).status, "ALIVE")

    def test_buried(self):
        s = snap(90, lambda i: 50 if i < 60 else 20_000, vol24=120)
        r = classify(s)
        self.assertEqual(r.status, "BURIED")
        self.assertEqual(r.dead_streak_days, 59)

    def test_new_coin_even_with_huge_volume(self):
        s = snap(3, lambda i: 2_000_000, vol24=5_000_000)
        self.assertEqual(classify(s).status, "NEW")

    def test_relaunch_is_new(self):
        s = snap(5, lambda i: 30_000, vol24=50_000)
        self.assertEqual(classify(s).status, "NEW")

    def test_comeback(self):
        s = snap(300, lambda i: 3_000, vol24=150_000)
        self.assertEqual(classify(s).status, "COMEBACK")

    def test_coma(self):
        s = snap(200, lambda i: 200_000 if 20 <= i <= 25 else 5_000, vol24=4_000)
        self.assertEqual(classify(s).status, "COMA")

    def test_recent_event_still_resurrected(self):
        # Auferstehung vor 4 Tagen, seitdem 30k pro Tag -> Basis heute nicht mehr tot, Status bleibt RESURRECTED
        s = snap(150, lambda i: 80_000 if i == 4 else (30_000 if i < 4 else 200), vol24=25_000)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertEqual(r.last_event.day, TODAY - timedelta(days=4))

    def test_old_event_is_alive(self):
        s = snap(150, lambda i: 80_000 if i == 20 else (30_000 if i < 20 else 200), vol24=25_000)
        r = classify(s)
        self.assertEqual(r.status, "ALIVE")
        self.assertEqual(len(r.events), 1)

    def test_low_liquidity_spike_not_celebrated(self):
        s = snap(200, lambda i: 100, vol24=20_000, liq=1_500)
        r = classify(s)
        self.assertNotIn(r.status, ("RESURRECTED", "COMEBACK"))
        self.assertTrue(any("Liquiditaet" in f for f in r.flags))

    def test_wash_and_few_buyers_flags(self):
        s = snap(200, lambda i: 100, vol24=500_000, liq=6_000, buyers=12)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertTrue(any("Wash" in f for f in r.flags))
        self.assertTrue(any("Kaeufer" in f for f in r.flags))

    def test_missing_days_count_as_zero(self):
        s = snap(100, lambda i: 0, vol24=15_000)
        s.daily = {}  # keine Kerzen = kein Handel
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertIn("keine Tageshistorie", r.flags)

    def test_twitching(self):
        # Harambe-Fall: monatelang tot, jetzt 1.6k Volumen bei 4k Liquiditaet
        s = snap(185, lambda i: 0, vol24=1_625, liq=4_118, buyers=28)
        r = classify(s)
        self.assertEqual(r.status, "TWITCHING")
        self.assertGreater(r.dead_streak_days, 150)

    def test_hidden_older_pools_flagged(self):
        s = snap(200, lambda i: 100, vol24=80_000)
        s.pools = [{"address": "A", "created": (NOW - timedelta(days=200)).isoformat(), "loaded": True},
                   {"address": "B", "created": (NOW - timedelta(days=190)).isoformat(), "loaded": False}]
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertTrue(any("Totphase nicht sicher" in f for f in r.flags))

    def test_event_marks_incomplete_history(self):
        s = snap(250, lambda i: 50_000 if i == 30 else 100, vol24=200)
        s.pools = [{"address": "B", "created": (NOW - timedelta(days=240)).isoformat(), "loaded": False}]
        ev = find_events(s)
        self.assertEqual(len(ev), 1)
        self.assertFalse(ev[0].complete_history)

    def test_short_dead_period_is_comeback(self):
        # nur 10 stille Tage vor dem Spike, davor normaler Handel -> keine Auferstehung
        s = snap(300, lambda i: 200 if i <= 11 else 5_000, vol24=150_000)
        r = classify(s)
        self.assertEqual(r.status, "COMEBACK")
        self.assertTrue(any("stille Tage" in f for f in r.flags))

    def test_single_blip_does_not_end_dead_period(self):
        # YZY-Fall: tot mit einzelnem 2.146-$-Tag dazwischen
        s = snap(300, lambda i: 2_146 if i == 8 else 300, vol24=200_000)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertGreater(r.dead_streak_days, 250)

    def test_new_pool_does_not_hide_history(self):
        # AU79-Fall: alter Hauptpool (API-Schnitt), dazu ein heute neuer Pool
        s = snap(500, lambda i: 100_000 if i <= 2 else (100 if i <= 182 else 0), vol24=380_000)
        s.pools = [{"address": "A", "created": (NOW - timedelta(days=500)).isoformat(), "loaded": True,
                    "first_candle": (TODAY - timedelta(days=182)).isoformat()},
                   {"address": "B", "created": (NOW - timedelta(days=1)).isoformat(), "loaded": True,
                    "first_candle": (TODAY - timedelta(days=1)).isoformat()}]
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertTrue(r.dead_streak_capped)

    def test_unknown_without_pools(self):
        s = Snapshot(mint="X", as_of=NOW, notes=["keine Pools bei GeckoTerminal gefunden"])
        r = classify(s)
        self.assertEqual(r.status, "UNKNOWN")

    def test_young_baseline_ignores_days_before_creation(self):
        # 35 Tage alt, erste 30 Tage tot, keine Tage vor Erstellung in der Basis
        s = snap(35, lambda i: 300, vol24=40_000)
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertLessEqual(r.dead_streak_days, 35)


class HistoryTests(unittest.TestCase):
    def test_find_events_two_resurrections(self):
        def f(i):
            if i in (100, 30):
                return 50_000
            if 90 <= i < 100:
                return 20_000   # erste Welle laeuft 10 Tage
            return 100
        s = snap(250, f, vol24=200)
        ev = find_events(s)
        self.assertEqual([e.day for e in ev], [TODAY - timedelta(days=100), TODAY - timedelta(days=30)])
        self.assertGreaterEqual(ev[1].dead_streak_days, 50)

    def test_dead_streak_stops_at_creation(self):
        s = snap(20, lambda i: 0, vol24=0)
        n, capped = dead_streak(s.daily, TODAY, 1000, s.created.date())
        self.assertEqual(n, 20)
        self.assertTrue(capped)

    def test_dead_streak_skips_ramp(self):
        # chomik-Fall: monatelang tot, dann 504 $, 3.997 $, Spike 45.621 $
        vols = {1: 72_449, 2: 169_646, 3: 45_621, 4: 3_997, 5: 504}
        s = snap(400, lambda i: vols.get(i, 5 if i < 180 else 2_000), vol24=55_000)
        n, capped = dead_streak(s.daily, TODAY - timedelta(days=3), 1000, s.created.date())
        self.assertEqual(n, 175)   # Tage 5..179 tot, Tag 4 ist Anlauf
        self.assertFalse(capped)

    def test_api_window_hides_old_history(self):
        # BONK-Fall: Kerzen erst ab Beginn des 180-Tage-Fensters, vorher kein Datenmaterial
        s = snap(1400, lambda i: 400_000 if i <= 182 else 0, vol24=350_000)
        s.pools = [{"address": "A", "created": (NOW - timedelta(days=1400)).isoformat(), "loaded": True,
                    "first_candle": (TODAY - timedelta(days=182)).isoformat()}]
        r = classify(s)
        self.assertEqual(r.status, "ALIVE")
        self.assertEqual(r.events, [])

    def test_dead_coin_inside_window_still_detected(self):
        # alter Pool, erste Kerze erst vor 3 Tagen: Fenster gilt als bekannt, Totphase davor ist echt
        s = snap(400, lambda i: 30_000 if i <= 3 else 0, vol24=40_000)
        s.pools = [{"address": "A", "created": (NOW - timedelta(days=400)).isoformat(), "loaded": True,
                    "first_candle": (TODAY - timedelta(days=3)).isoformat()}]
        r = classify(s)
        self.assertEqual(r.status, "RESURRECTED")
        self.assertTrue(r.dead_streak_capped)
        self.assertGreaterEqual(r.dead_streak_days, 170)

    def test_no_event_before_min_age(self):
        s = snap(40, lambda i: 50_000 if i == 25 else 0, vol24=0)
        self.assertEqual(find_events(s), [])


class IoTests(unittest.TestCase):
    def test_snapshot_roundtrip(self):
        s = snap(60, lambda i: i * 10.0, vol24=1234.5)
        s2 = snapshot_from_json(json.loads(json.dumps(snapshot_to_json(s))))
        self.assertEqual(s2.daily, s.daily)
        self.assertEqual(classify(s2).status, classify(s).status)

    def test_card_is_valid_svg(self):
        import xml.etree.ElementTree as ET
        r = classify(snap(200, lambda i: 200, vol24=80_000))
        r.symbol = "A&B<script>"
        svg = render_card(r)
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertNotIn("<script>", svg)
        with tempfile.TemporaryDirectory() as td:
            Path(td, "c.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
