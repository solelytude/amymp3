import os
import unittest
from unittest.mock import patch

from run_bots import build_api_command


class TestLocalBotAPIRunner(unittest.TestCase):
    def test_api_credentials_are_passed_to_server(self):
        with patch.dict(os.environ, {"TELEGRAM_API_ID": "12345",
                                     "TELEGRAM_API_HASH": "hash-value"}):
            command = build_api_command()
        self.assertIn("--api-id=12345", command)
        self.assertIn("--api-hash=hash-value", command)
        self.assertIn("--local", command)

    def test_missing_credentials_fail_before_startup(self):
        with patch.dict(os.environ, {"TELEGRAM_API_ID": "", "TELEGRAM_API_HASH": ""}):
            with self.assertRaises(SystemExit):
                build_api_command()


if __name__ == "__main__":
    unittest.main()
