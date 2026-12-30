import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

import upload_type
import bot


class UploadTypeTests(unittest.TestCase):
    def test_native_and_document_uploads(self):
        for mode, setting, method, mime in [
            ("abr", "auto", "send_audio", "audio/mpeg"),
            ("vbr", "auto", "send_audio", "audio/mpeg"),
            ("cbr", "auto", "send_audio", "audio/mpeg"),
            ("m4a", "auto", "send_audio", "audio/mp4"),
            ("opus", "auto", "send_voice", "audio/ogg"),
            ("opus", "document", "send_document", "application/octet-stream"),
            ("abr", "document", "send_document", "application/octet-stream"),
        ]:
            with self.subTest(mode=mode, setting=setting):
                api = MagicMock()
                for name in ("send_audio", "send_voice", "send_document"):
                    setattr(api, name, AsyncMock(return_value="sent"))
                upload = MagicMock()
                thumbnail = MagicMock() if mode in {"abr", "vbr", "cbr", "m4a"} and setting == "auto" else None
                result = asyncio.run(upload_type.send_output(
                    api, 1, upload, mode, setting, "caption", None, "reply", thumbnail=thumbnail))
                self.assertEqual(result, "sent")
                self.assertEqual(upload.mimetype, mime)
                call = getattr(api, method).await_args.kwargs
                self.assertEqual(call["caption"], "caption")
                self.assertEqual(call["reply_parameters"], "reply")
                if method == "send_audio" and thumbnail is not None:
                    self.assertIs(call["thumbnail"], thumbnail)
                else:
                    self.assertNotIn("thumbnail", call)
                for name in ("send_audio", "send_voice", "send_document"):
                    self.assertEqual(getattr(api, name).await_count, int(name == method))

    def test_options_layout(self):
        k = (1, 1159022476)
        rows = bot.options_keyboard(k).inline_keyboard
        self.assertEqual([[b.callback_data for b in row] for row in rows], [
            ["opt:editor", "opt:modes"], ["opt:clean", "opt:deletefiles"],
            ["opt:cover", "opt:filename"], ["opt:captions", "opt:upload"],
            ["users:panel", "opt:help"], ["opt:close"],
        ])
