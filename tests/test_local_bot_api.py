import os
import unittest
from unittest.mock import patch

from bot import build_application


class Builder:
    def __init__(self):
        self.calls = []
    def token(self, value):
        self.calls.append(("token", value)); return self
    def base_url(self, value):
        self.calls.append(("base_url", value)); return self
    def base_file_url(self, value):
        self.calls.append(("base_file_url", value)); return self
    def local_mode(self, value):
        self.calls.append(("local_mode", value)); return self
    def request(self, value):
        self.calls.append(("request", value)); return self
    def get_updates_request(self, value):
        self.calls.append(("get_updates_request", value)); return self
    def post_init(self, value):
        self.calls.append(("post_init", value)); return self
    def build(self):
        return self


class TestLocalBotAPI(unittest.TestCase):
    def test_routes_api_and_file_requests_to_local_server(self):
        builder = Builder()
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token",
                                     "TELEGRAM_BOT_API_BASE_URL": "http://127.0.0.1:8081/"}), \
             patch("bot.Application.builder", return_value=builder):
            result = build_application()
        self.assertIs(result, builder)
        self.assertIn(("base_url", "http://127.0.0.1:8081/bot"), builder.calls)
        self.assertIn(("base_file_url", "http://127.0.0.1:8081/file/bot"), builder.calls)
        self.assertIn(("local_mode", True), builder.calls)

    def test_local_server_endpoint_is_configurable(self):
        builder = Builder()
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token",
                                     "TELEGRAM_BOT_API_BASE_URL": "http://localhost:9000"}), \
             patch("bot.Application.builder", return_value=builder):
            build_application()
        self.assertIn(("base_url", "http://localhost:9000/bot"), builder.calls)
        self.assertIn(("base_file_url", "http://localhost:9000/file/bot"), builder.calls)


if __name__ == "__main__":
    unittest.main()
