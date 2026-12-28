"""Per-chat Telegram message history for Delete Files."""
import asyncio
import logging
from telegram.ext import ExtBot
from telegram.error import TelegramError, RetryAfter

log = logging.getLogger(__name__)
store = None

def record(chat, mid, owner=None, outgoing=True):
    if store is None or not chat or not mid:
        return
    db = store.db
    db.execute("CREATE TABLE IF NOT EXISTS message_history (chat INTEGER, mid INTEGER, owner INTEGER, outgoing INTEGER, PRIMARY KEY(chat,mid))")
    db.execute("INSERT OR REPLACE INTO message_history VALUES (?,?,?,?)", (chat, mid, owner, int(outgoing)))
    db.commit()

class TrackingBot(ExtBot):
    async def _post(self, endpoint, data=None, **kwargs):
        result = await super()._post(endpoint, data=data, **kwargs)
        if endpoint.startswith(("send", "forward", "copy")):
            for msg in result if isinstance(result, list) else [result]:
                if isinstance(msg, dict) and isinstance(msg.get("chat"), dict):
                    record(msg["chat"]["id"], msg.get("message_id"))
        return result

async def observe(update, ctx):
    msg = update.message
    if msg and update.effective_user and update.effective_chat:
        record(update.effective_chat.id, msg.message_id, update.effective_user.id, False)

async def delete_recent(bot, chat, limit, exclude):
    db = store.db
    db.execute("CREATE TABLE IF NOT EXISTS message_history (chat INTEGER, mid INTEGER, owner INTEGER, outgoing INTEGER, PRIMARY KEY(chat,mid))")
    rows = db.execute("SELECT mid FROM message_history WHERE chat=? AND outgoing=1 AND mid!=? ORDER BY mid DESC LIMIT ?", (chat, exclude, limit)).fetchall()
    ok = failed = 0
    for (mid,) in rows:
        try:
            for attempt in range(3):
                try:
                    accepted = await bot.delete_message(chat_id=chat, message_id=mid)
                    break
                except RetryAfter as exc:
                    if attempt == 2:
                        raise
                    delay = exc.retry_after
                    await asyncio.sleep(float(delay.total_seconds() if hasattr(delay, "total_seconds") else delay) + 0.1)
            if not accepted:
                failed += 1
                continue
        except TelegramError:
            failed += 1
            continue
        db.execute("DELETE FROM message_history WHERE chat=? AND mid=?", (chat, mid))
        db.commit()
        ok += 1
    return ok, failed
