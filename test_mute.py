import unittest

from mute import is_muted, reason

MUTED = {
    "MINT1": "by mint",
    "symbol:DEADPULSE": "own token",
    "name:deadcoinpulse": "own name",
}


class MuteTest(unittest.TestCase):
    def test_mint(self):
        self.assertEqual(reason({"mint": "MINT1", "symbol": "X", "name": "x"}, MUTED), "by mint")

    def test_symbol_variants(self):
        for sym in ("DEADPULSE", "deadpulse", "$DeadPulse", "DEAD-PULSE"):
            self.assertTrue(is_muted({"mint": "M", "symbol": sym, "name": "anything"}, MUTED), sym)

    def test_symbol_must_match_exactly(self):
        self.assertFalse(is_muted({"mint": "M", "symbol": "DEADPULSE2", "name": "other"}, MUTED))
        self.assertFalse(is_muted({"mint": "M", "symbol": "PULSE", "name": "other"}, MUTED))

    def test_name_contains(self):
        self.assertTrue(is_muted({"mint": "M", "symbol": "ABC", "name": "Dead Coin Pulse Official"}, MUTED))
        self.assertFalse(is_muted({"mint": "M", "symbol": "ABC", "name": "Dead Coin"}, MUTED))

    def test_missing_fields(self):
        self.assertFalse(is_muted({"mint": "M"}, MUTED))


if __name__ == "__main__":
    unittest.main()
