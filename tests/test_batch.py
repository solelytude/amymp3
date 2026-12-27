import asyncio, tempfile, unittest
from pathlib import Path
from mutagen.id3 import ID3, TIT2, TXXX, APIC
from encoder import run, convert
from storage import Store

class TestBatchFeatures(unittest.TestCase):
    def test_trim_and_tags(self):
        async def test():
            with tempfile.TemporaryDirectory() as d:
                src=Path(d)/"source.mp3"; dst=Path(d)/"out.mp3"
                await run("ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=3","-y",src)
                tags=ID3(src); tags.add(TIT2(encoding=3,text="Example"))
                tags.add(TXXX(encoding=3,desc="custom",text="value"))
                tags.add(APIC(encoding=3,mime="image/png",type=3,desc="cover",data=b"test-image"))
                tags.save(src)
                a,b=await convert(src,dst,"abr",144,0.5,2)
                self.assertAlmostEqual(a,1.5,places=2)
                self.assertLess(abs(a-b),0.25)
                out=ID3(dst)
                self.assertEqual(str(out["TIT2"]),"Example")
                self.assertEqual(str(out["TXXX:custom"]),"value")
                self.assertEqual(out.getall("APIC")[0].data,b"test-image")
                with self.assertRaises(ValueError): await convert(src,dst,"abr",144,2,4)
        asyncio.run(test())
