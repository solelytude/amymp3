import unittest
from io import BytesIO
from unittest.mock import patch
from PIL import Image
from output_options import resize_cover, output_name

class OutputOptionsTests(unittest.TestCase):
    def image(self, size):
        out = BytesIO()
        Image.new("RGB", size).save(out, "PNG")
        return out.getvalue()

    def test_resize(self):
        data = resize_cover(self.image((650, 550)))
        with Image.open(BytesIO(data)) as im:
            self.assertEqual(im.size, (600, 507))
            self.assertEqual(im.format, "JPEG")
        self.assertIsNone(resize_cover(self.image((400, 500))))

    def test_names(self):
        class Media:
            tags = {"artist": ["A"], "title": ["T"], "tracknumber": ["03/12"]}
        with patch("output_options.File", return_value=Media()):
            self.assertEqual(output_name("x", "old.wav", ".mp3", "artist"), "A - T.mp3")
            self.assertEqual(output_name("x", "old.wav", ".mp3", "number"), "03 - T.mp3")
            self.assertEqual(output_name("x", "old.wav", ".mp3", "original"), "old.mp3")
