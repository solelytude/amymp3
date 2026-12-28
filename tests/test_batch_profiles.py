import unittest
from profiles import DEFAULTS, validate

class BatchProfilesTests(unittest.TestCase):
    def test_audio_bitrates(self):
        for mode in ("opus", "m4a"):
            self.assertEqual(validate(mode, "128"), 128)
            self.assertEqual(DEFAULTS[mode], [20] if mode == "opus" else [144])
            with self.assertRaises(ValueError):
                validate(mode, "0")

    def test_defaults(self):
        self.assertEqual(DEFAULTS["abr"], [80,140,144,175,220,250])
        self.assertEqual(DEFAULTS["vbr"], [2,3,4,5,6,8])

    def test_existing_modes(self):
        self.assertEqual(validate("vbr", "0"), 0)
        self.assertEqual(validate("abr", "144"), 144)
        with self.assertRaises(ValueError):
            validate("cbr", "321")
