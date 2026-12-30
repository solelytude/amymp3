import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import bot
from storage import Store


class OptionsUsersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"DATA_DIR": self.tmp.name,
            "ALLOWED_USER_IDS": "123,456", "BOT_ADMIN_IDS": ""})
        self.env.start()
        self.store = Store()
        self.old = bot.store
        bot.store = self.store
        bot.editing.clear()

    def tearDown(self):
        bot.store = self.old
        self.store.db.close()
        self.env.stop()
        self.tmp.cleanup()
        bot.editing.clear()

    def test_seed_and_persistence(self):
        self.assertTrue(bot.is_admin((1, 1159022476)))
        self.assertTrue(bot.allowed((1, 123)))
        self.assertFalse(bot.allowed((1, 999)))
        users = bot.authorized_users()
        users.remove(123)
        users.add(999)
        bot.save_users(users)
        self.assertFalse(bot.allowed((1, 123)))
        self.assertTrue(bot.allowed((1, 999)))
        self.assertTrue(bot.allowed((1, 1159022476)))

    def test_menu_and_caption(self):
        k = (1, 1159022476)
        self.assertEqual(len(bot.menu(k, "abc").inline_keyboard[0]), 6)
        self.assertEqual(bot.options_keyboard(k).inline_keyboard[4][0].callback_data, "users:panel")
        self.assertNotIn("users:panel", [b.callback_data for row in bot.options_keyboard((1, 123)).inline_keyboard for b in row])
        query = MagicMock()
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.data = "opt:captions"
        update = MagicMock()
        update.callback_query = query
        update.effective_chat.id, update.effective_user.id = k
        asyncio.run(bot.callback(update, MagicMock()))
        rows = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([row[0].callback_data for row in rows],
                         ["captiontype:original", "captiontype:specs", "captiontype:none", "opt:back"])
        query.data = "captiontype:specs"
        asyncio.run(bot.callback(update, MagicMock()))
        self.assertEqual(self.store.get(["caption_type", *k]), "specs")
        query.data = "captiontype:none"
        asyncio.run(bot.callback(update, MagicMock()))
        self.assertEqual(self.store.get(["caption_type", *k]), "none")

    def test_admin_add_remove_and_reject_nonadmin(self):
        k = (1, 1159022476)
        query = MagicMock()
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        update = MagicMock()
        update.callback_query = query
        update.effective_chat.id, update.effective_user.id = k
        query.data = "users:add"
        asyncio.run(bot.callback(update, MagicMock()))
        update.effective_message.text = "789"
        update.effective_message.reply_text = AsyncMock()
        asyncio.run(bot.text_handler(update, MagicMock()))
        self.assertTrue(bot.allowed((1, 789)))
        query.data = "users:remove:789"
        asyncio.run(bot.callback(update, MagicMock()))
        self.assertFalse(bot.allowed((1, 789)))
        query.data = "users:remove:1159022476"
        asyncio.run(bot.callback(update, MagicMock()))
        self.assertTrue(bot.allowed(k))
        update.effective_user.id = 123
        query.data = "users:remove:456"
        asyncio.run(bot.callback(update, MagicMock()))
        self.assertTrue(bot.allowed((1, 456)))
