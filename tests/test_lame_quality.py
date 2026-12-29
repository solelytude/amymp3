import unittest
from profiles import lame_args

class LameQualityTests(unittest.TestCase):
    def test_abr(self):
        self.assertEqual(lame_args("abr", 144), ["-q", "0", "--abr", "144"])

    def test_vbr(self):
        self.assertEqual(lame_args("vbr", 3), ["-q", "0", "-V", "3"])

    def test_cbr(self):
        self.assertEqual(lame_args("cbr", 128), ["-q", "0", "--cbr", "-b", "128"])

    def test_no_forced_stereo_or_filter(self):
        for mode, level in (("abr", 144), ("vbr", 3), ("cbr", 128)):
            args = lame_args(mode, level)
            self.assertNotIn("-m", args)
            self.assertNotIn("--lowpass", args)
            self.assertNotIn("--noath", args)
            self.assertNotIn("--notemp", args)

if __name__ == "__main__":
    unittest.main()
