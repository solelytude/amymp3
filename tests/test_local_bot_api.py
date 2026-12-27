import os
import unittest
from unittest.mock import patch

from bot import build_application


class TestLocalBotAPI(unittest.TestCase):
    def test_routes_api_and_file_requests_to_local_server(self):
        for base in ("http://127.0.0.1:8081", "http://localhost:9000"):
            with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123456:TEST_TOKEN",
                                         "TELEGRAM_BOT_API_BASE_URL": base + "/"}):
                app = build_application()
                self.assertEqual(app.bot.base_url, base + "/bot123456:TEST_TOKEN")
                self.assertEqual(app.bot.base_file_url, base + "/file/bot123456:TEST_TOKEN")
                self.assertTrue(app.bot.local_mode)

if __name__ == "__main__":
    unittest.main()
