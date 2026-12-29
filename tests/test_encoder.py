import unittest, tempfile, asyncio
from pathlib import Path
from profiles import lame_args, validate
from encoder import run, convert

class TestEncoder(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(lame_args("abr",144),["-q","0","--abr","144"])
        self.assertEqual(lame_args("vbr",3),["-q","0","-V","3"])
        self.assertEqual(lame_args("cbr",128),["-q","0","--cbr","-b","128"])
        with self.assertRaises(ValueError): validate("vbr",10)
    def test_conversion(self):
        async def test():
            with tempfile.TemporaryDirectory() as d:
                src=Path(d)/"in.m4a"
                await run("ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=2","-metadata","title=Example","-y",src)
                for mode,level,ext in [("abr",144,"mp3"),("vbr",3,"mp3"),("cbr",128,"mp3"),("opus",20,"opus"),("m4a",144,"m4a")]:
                    a,b=await convert(src,Path(d)/("out."+ext),mode,level)
                    self.assertLessEqual(abs(a-b),0.25)
        asyncio.run(test())
