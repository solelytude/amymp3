import unittest, tempfile, asyncio
from io import BytesIO
from PIL import Image
from pathlib import Path
from profiles import lame_args, validate
from encoder import run, convert, specs_caption, encoding_settings
from output_options import telegram_thumbnail
from mutagen.mp4 import MP4, MP4Cover
from mutagen.id3 import ID3, APIC

class TestEncoder(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(lame_args("abr",144),["-q","0","--abr","144"])
        self.assertEqual(lame_args("vbr",3),["-q","0","-V","3"])
        self.assertEqual(lame_args("cbr",128),["-q","0","--cbr","-b","128"])
        self.assertEqual(encoding_settings("abr",144), "-q 0 --abr 144")
        self.assertEqual(encoding_settings("vbr",4), "-q 0 -V 4")
        with self.assertRaises(ValueError): validate("vbr",10)
    def test_conversion(self):
        async def test():
            with tempfile.TemporaryDirectory() as d:
                src=Path(d)/"in.m4a"
                await run("ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=2","-metadata","title=Example","-y",src)
                # Add a small embedded cover to exercise MP4 -> ID3 artwork transfer.
                mp4 = MP4(src)
                image_buffer = BytesIO()
                Image.new("RGB", (64, 64), "blue").save(image_buffer, format="JPEG")
                mp4.tags["covr"] = [MP4Cover(image_buffer.getvalue(), imageformat=MP4Cover.FORMAT_JPEG)]
                mp4.save()
                for mode,level,ext in [("abr",144,"mp3"),("vbr",3,"mp3"),("cbr",128,"mp3"),("opus",20,"opus"),("m4a",144,"m4a")]:
                    output = Path(d)/("out."+ext)
                    a,b=await convert(src,output,mode,level)
                    self.assertLessEqual(abs(a-b),0.25)
                    if mode == "abr":
                        payload = output.read_bytes()[:16384]
                        self.assertTrue(b"Xing" in payload or b"Info" in payload,
                                        "MP3 Xing/Info frame was lost during tag transfer")
                        tags = ID3(output)
                        self.assertEqual(str(tags.get("TIT2")), "Example")
                        self.assertTrue(tags.getall("APIC"), "MP4 cover was not transferred")
                        thumb = telegram_thumbnail(output)
                        self.assertTrue(thumb and thumb[:2] == bytes((255, 216)),
                                        "MP3 embedded cover was not converted to a JPEG thumbnail")
                        self.assertLessEqual(len(thumb), 200 * 1024)
                        caption = await specs_caption(output, {
                            "encoding_time": 1.0, "cpu_avg": 10.0, "ram_peak": 20.0,
                            "encoding_settings": encoding_settings("abr", 144),
                        })
                        self.assertIn("Encoding settings: -q 0 --abr 144", caption)
                        self.assertLess(caption.index("Encoding settings:"),
                                        caption.index("Encoding time:"))
        asyncio.run(test())
