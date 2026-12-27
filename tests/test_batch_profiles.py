import unittest
from profiles import DEFAULTS, validate

class BatchProfilesTests(unittest.TestCase):
    def test_audio_bitrates(self):
        for mode in ("opus", "m4a"):
            self.assertEqual(validate(mode, "128"), 128)
            self.assertEqual(DEFAULTS[mode], [192])
            with self.assertRaises(ValueError):
                validate(mode, "0")

    def test_existing_modes(self):
        self.assertEqual(validate("vbr", "0"), 0)
        self.assertEqual(validate("abr", "144"), 144)
        with self.assertRaises(ValueError):
            validate("cbr", "321")
