import asyncio
import logging
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from io import BytesIO

from telegram import (
    ReplyParameters,
    BotCommand, InlineKeyboardButton as B, InlineKeyboardMarkup as K,
    InputFile, MenuButtonCommands,
)
from telegram.error import NetworkError, RetryAfter, TelegramError, TimedOut
from telegram.request import HTTPXRequest
import delete_files
from telegram.ext import TypeHandler
from telegram import Update
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters,
)

from profiles import DEFAULTS, validate
from output_options import output_name, telegram_thumbnail
from encoder import convert
from storage import Store
from file_cache import (
    CACHE_DIR, ACTIVE_PATHS, clean_storage, cleanup_expired_cache,
    disk_wait_seconds, get_cached_telegram_file, managed_storage_usage,
    storage_budget_bytes,
)

logging.basicConfig(level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper()),
                    format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("anymp3")
store = None
batches, active, editing = {}, {}, {}
processing_tasks = {}
lock = asyncio.Semaphore(1)
DEBOUNCE = 2.5
MAX_INPUT_BYTES = 2000 * 1024 * 1024
MAX_OUTPUT_BYTES = 2000 * 1024 * 1024
MODES = ("abr", "vbr", "cbr")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DEFAULT_ADMIN_ID = 1159022476


def parse_ids(value):
    return {int(x.strip()) for x in (value or "").split(",")
            if x.strip().isdigit() and int(x.strip()) > 0}


def admin_ids():
    return parse_ids(os.getenv("BOT_ADMIN_IDS", "")) or {DEFAULT_ADMIN_ID}


def is_admin(k):
    return k[1] in admin_ids()


def authorized_users():
    users = store.get(["authorized_users"])
    if users is None:
        users = sorted(parse_ids(os.getenv("ALLOWED_USER_IDS", "")) | admin_ids())
        store.put(["authorized_users"], users)
    return set(users) | admin_ids()


def save_users(users):
    store.put(["authorized_users"], sorted(users))


def users_keyboard():
    return keyboard([
        [("➕ Add Users", "users:add"), ("❌ Remove Users", "users:remove")],
        [("🗒 Users List", "users:list")], [("⬅ Back", "opt:back")],
    ])


def removable_keyboard():
    rows = [[(str(uid), f"users:remove:{uid}")]
            for uid in sorted(authorized_users() - admin_ids())]
    return keyboard(rows + [[("⬅ Back", "users:panel")]])


def build_application():
    """Route Bot API and file transfers through the local server with long I/O timeouts."""
    base = os.getenv("TELEGRAM_BOT_API_BASE_URL", "http://127.0.0.1:8081").rstrip("/")
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    request = HTTPXRequest(connection_pool_size=16, connect_timeout=30,
                           read_timeout=600, write_timeout=600, pool_timeout=60)
    updates = HTTPXRequest(connection_pool_size=4, connect_timeout=15,
                           read_timeout=40, write_timeout=30, pool_timeout=15)
    bot = delete_files.TrackingBot(token=token, base_url=f"{base}/bot", base_file_url=f"{base}/file/bot", local_mode=True, request=request, get_updates_request=updates)
    return Application.builder().bot(bot).post_init(post_init).build()


def keyboard(rows):
    return K([[B(label, callback_data=data) for label, data in row] for row in rows])


def key(update):
    return (update.effective_chat.id, update.effective_user.id)


def allowed(k):
    return k[1] in authorized_users()


def mode(k):
    return store.get(["mode", *k], "abr")


def values(k, selected_mode):
    saved = store.get(["levels", *k, selected_mode], DEFAULTS[selected_mode])
    # Upgrade legacy defaults without overwriting user-customized levels.
    old = {"abr": [80,140,144,155,185,220,250], "vbr": [1,3,5,7],
           "m4a": [192], "opus": [192]}
    if selected_mode in old and saved == old[selected_mode]:
        saved = list(DEFAULTS[selected_mode])
        store.put(["levels", *k, selected_mode], saved)
    return saved


def menu(k, token, cut=False):
    selected_mode = mode(k)
    vals = values(k, selected_mode)
    width = 6 if selected_mode in MODES else 3
    rows = [[(str(v), f"pick:{token}:{selected_mode}:{v}")
             for v in vals[i:i + width]] for i in range(0, len(vals), width)]
    rows.append([("🎙 Opus", f"pick:{token}:opus:{values(k, 'opus')[0]}"),
                 ("🔉 m4a", f"pick:{token}:m4a:{values(k, 'm4a')[0]}")])
    if not cut:
        rows.append([("✂️ Duration", f"duration:{token}"), ("❌ Cancel", f"cancel:{token}")])
    else:
        rows.append([("❌ Cancel", f"cancel:{token}")])
    return keyboard(rows)


def options_keyboard(k):
    rows = [
        [("Levels Editor", "opt:editor"), ("Encoding Mode", "opt:modes")],
        [("Clean Storage", "opt:clean"), ("Delete Files", "opt:deletefiles")],
        [("Cover Art", "opt:cover"), ("Output File Name", "opt:filename")],
        [("Caption Type", "opt:captions"), ("Upload Type", "opt:upload")],
    ]
    if is_admin(k):
        rows.append([("Manage Users", "users:panel"), ("Help", "opt:help")])
    else:
        rows.append([("Help", "opt:help")])
    rows.append([("❌ Close", "opt:close")])
    return keyboard(rows)


async def show(k, ctx, token):
    await asyncio.sleep(DEBOUNCE)
    batch = batches.get(k)
    if (not batch or batch["token"] != token or batch.get("shown")
            or time.monotonic() - batch["last"] < DEBOUNCE):
        return
    batch["shown"] = True
    files = batch["files"]
    total = sum(f["size"] for f in files)
    await ctx.bot.send_message(
        k[0], f"{len(files)} Files | {total / 1048576:.1f} MB | {mode(k).upper()} Target Bitrate:",
        reply_markup=menu(k, token))


async def receive_message(update, ctx, message=None):
    k = key(update)
    if not allowed(k):
        return
    msg = message or update.effective_message
    media = msg.document or msg.audio or msg.voice or msg.video or msg.video_note
    if not media:
        return
    size = int(getattr(media, "file_size", 0) or 0)
    if size > MAX_INPUT_BYTES:
        await msg.reply_text("❌ Input exceeds the 2000 MiB Local Bot API limit.")
        return
    if k not in batches or batches[k].get("shown"):
        batches[k] = {"files": [], "token": uuid.uuid4().hex[:12], "last": time.monotonic()}
    name = getattr(media, "file_name", None) or f"media_{msg.message_id}"
    name = Path(str(name).replace("\\", "/")).name
    item = {
        "id": media.file_id, "unique_id": getattr(media, "file_unique_id", None),
        "name": name, "size": int(getattr(media, "file_size", 0) or 0),
        "caption": msg.caption, "source": msg.message_id,
    }
    batch = batches[k]
    batch["files"].append(item)
    batch["last"] = time.monotonic()
    ctx.application.create_task(show(k, ctx, batch["token"]))


async def wait_for_disk(file_size, protected=()):
    cleanup_expired_cache()
    required = 64 * 1024 * 1024 + int(file_size or 0)
    delay = disk_wait_seconds(required, protected=protected)
    if delay is None:
        raise OSError("Insufficient managed disk space after cache cleanup")


FAILURES = {
    "DOWNLOAD": "Telegram download failed. Check connectivity, available disk space and the original file; resend it if necessary.",
    "ENCODING": "The media could not be decoded or encoded. Check that it contains audio and is not damaged; try another copy or profile.",
    "UPLOAD": "Telegram could not receive the output. Check connectivity and retry; the service may be temporarily unavailable.",
    "DISK": "Not enough managed disk space. Clean Storage or try a smaller file.",
    "OTHER": "An unexpected processing error occurred. Retry the file or check the deployment logs.",
}

def failure_kind(exc, stage):
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
        return "DISK"
    if "disk space" in str(exc).lower():
        return "DISK"
    return stage if stage in FAILURES else "OTHER"

async def progress(status, stage, name, index, total):
    if status:
        try:
            await status.edit_text(f"{stage} {name}\n\n🔃 Processing {index}/{total} ...   /cancel")
        except TelegramError:
            logger.warning("Could not update progress")

async def _process_batch_locked(k, ctx, files, selected_mode, level, cut, status_message):
    successes, failures = 0, []
    total = len(files)
    store.put(["last_batch", *k], files)
    async with lock:
        try:
            for index, item in enumerate(files, 1):
                stage = "DOWNLOAD"
                try:
                    await progress(status_message, "📥 Downloading", item["name"], index, total)
                    await wait_for_disk(item["size"])
                    source_path, _ = await get_cached_telegram_file(ctx.bot, item["id"], item.get("unique_id"))
                    ACTIVE_PATHS.add(source_path)
                    try:
                        stage = "ENCODING"
                        await progress(status_message, "🗜 Encoding", item["name"], index, total)
                        ext = {"opus": ".opus", "m4a": ".m4a"}.get(selected_mode, ".mp3")
                        filename = output_name(source_path, item["name"], ext, store.get(["output_name", *k], "original"))
                        with tempfile.TemporaryDirectory(prefix="anymp3_", dir=DATA_DIR) as td:
                            destination = Path(td) / ("output" + ext)
                            from encoder import measure_convert, specs_caption
                            elapsed, output_duration, metrics = await measure_convert(source_path, destination, selected_mode, level, *(cut or (None, None)), cover_policy=store.get(["cover_art", *k], "original"))
                            if not destination.exists() or not destination.stat().st_size:
                                raise RuntimeError("Encoder produced no output")
                            if destination.stat().st_size > MAX_OUTPUT_BYTES:
                                raise RuntimeError("Output exceeds the 2000 MiB Local Bot API limit.")
                            stage = "UPLOAD"
                            await progress(status_message, "📤 Uploading", item["name"], index, total)
                            caption = f"/again_{item['source']}"
                            original_caption = item.get("caption") or ""
                            caption_type = store.get(["caption_type", *k], "original")
                            parse_mode = None
                            if caption_type == "none":
                                caption = None
                            elif caption_type == "specs":
                                import html
                                spec = await specs_caption(destination, metrics)
                                caption = "<code>" + html.escape(spec[:850]) + "</code>\n" + caption
                                parse_mode = "HTML"
                            elif original_caption:
                                caption = original_caption[:1024-len(caption)-1] + "\n" + caption
                            sent = None
                            for attempt in range(3):
                                try:
                                    with destination.open("rb") as stream:
                                        upload = InputFile(stream, filename=filename)
                                        from upload_type import send_output
                                        upload_type = store.get(["upload_type", *k], "auto")
                                        thumbnail = None
                                        if upload_type == "auto" and selected_mode in MODES + ("m4a",):
                                            cover = telegram_thumbnail(destination)
                                            if cover:
                                                thumbnail = InputFile(BytesIO(cover), filename="cover.jpg")
                                        sent = await send_output(ctx.bot, k[0], upload, selected_mode,
                                            upload_type, caption, parse_mode,
                                            ReplyParameters(message_id=item["source"], allow_sending_without_reply=True),
                                            thumbnail=thumbnail)
                                    break
                                except (NetworkError, TimedOut, RetryAfter) as exc:
                                    if attempt == 2:
                                        raise
                                    delay = getattr(exc, "retry_after", 2 ** (attempt + 1))
                                    if hasattr(delay, "total_seconds"):
                                        delay = delay.total_seconds()
                                    await asyncio.sleep(min(float(delay), 60))
                            try:
                                store.put(["original", *k, sent.message_id], item)
                                store.put(["source", *k, item["source"]], item)
                                outputs = store.get(["outputs", *k], [])
                                outputs.append(sent.message_id)
                                store.put(["outputs", *k], outputs)
                            except Exception:
                                logger.exception("Could not persist output history")
                            successes += 1
                    finally:
                        ACTIVE_PATHS.discard(source_path)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("Processing failed for %s", item["name"])
                    failures.append({"name": item["name"], "kind": failure_kind(exc, stage),
                                     "detail": str(exc)[:300] or type(exc).__name__})
        except asyncio.CancelledError:
            if status_message:
                try:
                    await status_message.edit_text("✖️ Processing cancelled.")
                except TelegramError:
                    pass
            raise
        finally:
            if status_message:
                try:
                    await status_message.delete()
                except TelegramError:
                    pass
    store.put(["failures", *k], failures)
    lines = [f"✔️ {successes} {'File' if successes == 1 else 'Files'} Encoded"]
    if failures:
        lines.append(f"✖️ {len(failures)} {'File' if len(failures) == 1 else 'Files'} Failed /reason")
    lines.append("/again")
    await ctx.bot.send_message(k[0], "\n\n".join(lines))


async def process(k, ctx, files, selected_mode, level, cut, status_message):
    # The outer finally also runs when cancellation happens while waiting for the
    # single-worker semaphore, so no Processing… message can be stranded.
    try:
        await _process_batch_locked(k, ctx, files, selected_mode, level, cut, status_message)
    finally:
        if status_message:
            try:
                await status_message.delete()
            except TelegramError:
                pass


async def again(update, ctx):
    k = key(update)
    if not allowed(k):
        return
    msg = update.effective_message
    args = getattr(ctx, "args", []) or []
    if args:
        if not str(args[0]).isdigit():
            return await msg.reply_text("Use /again or /again_<source message ID>.")
        item = store.get(["source", *k, int(args[0])])
        if item is None:
            item = store.get(["original", *k, int(args[0])])
        files = [item] if item else []
    elif msg.reply_to_message:
        item = store.get(["original", *k, msg.reply_to_message.message_id])
        files = [item] if item else []
    else:
        files = store.get(["last_batch", *k], [])
    if not files:
        return await msg.reply_text("Original source unavailable. Send the files again.")
    # Forward the original messages, as in AnyMedia; retain the original source ID
    # so subsequent retries and captions continue to refer to the same source.
    restored = []
    for item in files:
        try:
            await ctx.bot.forward_message(chat_id=k[0], from_chat_id=k[0], message_id=item["source"])
            restored.append(item)
        except TelegramError:
            logger.warning("Could not forward source %s; reusing Telegram file ID", item["source"])
            restored.append(item)
    batch = {"files": restored, "last": time.monotonic() - DEBOUNCE,
             "token": uuid.uuid4().hex[:12]}
    batches[k] = batch
    await show(k, ctx, batch["token"])

async def indexed_again(update, ctx):
    match = re.fullmatch(r"/again_([0-9]+)(?:@\w+)?", (update.effective_message.text or "").split()[0])
    if match:
        from types import SimpleNamespace
        await again(update, SimpleNamespace(args=[match.group(1)], bot=ctx.bot, application=ctx.application))

async def reason(update, ctx):
    k = key(update)
    if not allowed(k):
        return
    failures = store.get(["failures", *k], [])
    if not failures:
        return await update.effective_message.reply_text("No failed files in the last batch.")
    lines = ["Failure reasons:"]
    for f in failures:
        lines.append(f"{f['name']} — {f['kind']}\n{FAILURES.get(f['kind'], FAILURES['OTHER'])}")
    await update.effective_message.reply_text("\n\n".join(lines)[:4096])


async def cancel(update, ctx):
    k = key(update)
    if not allowed(k):
        return
    batches.pop(k, None)
    editing.pop(k, None)
    tasks = processing_tasks.get(k, set())
    for task in tuple(tasks):
        if not task.done():
            task.cancel()
    await update.effective_message.reply_text("❌ Cancelled pending selection or processing.")


async def help_command(update, ctx):
    if allowed(key(update)):
        await update.effective_message.reply_text(
            "AnyMP3 Help\nSend audio files and select an encoding mode and level. "
            "Use /options for profiles, captions and storage. /cancel stops pending work. "
            "/again <output message ID> reuses the source.")


async def options(update, ctx):
    k = key(update)
    if allowed(k):
        await update.effective_message.reply_text("AnyMP3 Options",
                                                  reply_markup=options_keyboard(k))


async def monthly(update, ctx):
    if allowed(key(update)):
        await update.effective_message.reply_text("Railway usage is not configured for this bot.")


async def start(update, ctx):
    if allowed(key(update)):
        await update.effective_message.reply_text(
            "Welcome to AnyMP3. Send audio files, then choose an encoding profile.\n"
            "Use /options for settings, /cancel to stop, and /again to reuse a source.")


def parse_time(value):
    parts = value.split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts):
        raise ValueError("Invalid time")
    if len(parts) > 1 and any(float(p) >= 60 for p in parts[1:]):
        raise ValueError("Invalid minutes or seconds")
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + float(part)
    return seconds


async def callback(update, ctx):
    query = update.callback_query
    k = key(update)
    if not allowed(k):
        return await query.answer("Access denied", show_alert=True)
    await query.answer()
    data = query.data or ""

    if data.startswith("users:"):
        if not is_admin(k):
            return
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        if action == "panel":
            editing.pop(k, None)
            return await query.edit_message_text("User management", reply_markup=users_keyboard())
        if action == "list":
            editing.pop(k, None)
            body = "Authorized users:\n" + "\n".join(
                f"{uid}{' (admin)' if uid in admin_ids() else ''}" for uid in sorted(authorized_users()))
            return await query.edit_message_text(body[:4096], reply_markup=users_keyboard())
        if action == "add":
            editing[k] = ("user_add",)
            return await query.edit_message_text("Send the numeric Telegram user ID to add.",
                reply_markup=keyboard([[("⬅ Back", "users:panel")]]))
        if action == "remove":
            editing.pop(k, None)
            notice = ""
            if len(parts) == 3 and parts[2].isdigit():
                uid = int(parts[2])
                users = authorized_users()
                if uid in admin_ids():
                    notice = "Administrators cannot be removed."
                elif uid in users:
                    users.remove(uid)
                    save_users(users)
                    notice = f"User {uid} removed."
                else:
                    notice = "User not found."
            removable = authorized_users() - admin_ids()
            body = (notice + "\n\n" if notice else "") + (
                "Select a user ID to remove:" if removable else "No removable users.")
            return await query.edit_message_text(body, reply_markup=removable_keyboard())
        return

    if data == "opt:close":
        editing.pop(k, None)
        return await query.delete_message()
    if data in ("opt:cover", "opt:filename"):
        kind = data.split(":")[1]
        keyname = "cover_art" if kind == "cover" else "output_name"
        choices = ([("original", "Original"), ("600p", "600p"), ("none", "No Cover")]
                   if kind == "cover" else
                   [("original", "Original"), ("artist", "Artist - Title"), ("number", "Number - Title")])
        current = store.get([keyname, *k], "original")
        return await query.edit_message_text(
            "Cover Art" if kind == "cover" else "Output File Name",
            reply_markup=keyboard([[((("✓ " if current == value else "") + label), f"output:{kind}:{value}")]
                                  for value, label in choices] + [[("⬅ Back", "opt:back")]]))
    if data.startswith("output:"):
        _, kind, value = data.split(":")
        allowed_values = {"cover": {"original", "600p", "none"}, "filename": {"original", "artist", "number"}}
        if kind not in allowed_values or value not in allowed_values[kind]:
            return
        store.put(["cover_art" if kind == "cover" else "output_name", *k], value)
        return await query.edit_message_text("Output preference saved.", reply_markup=options_keyboard(k))
    if data == "opt:errors":
        return await query.edit_message_text("Errors and Causes:\n\n" + "\n\n".join(f"{k}: {v}" for k, v in FAILURES.items()), reply_markup=keyboard([[("⬅ Back", "opt:help")]]))
    if data == "opt:help":
        return await query.edit_message_text(
            "Send audio or video files, choose a profile, and wait for the batch. /cancel stops processing. /again repeats the last batch; /again_ID repeats one source. /reason explains failures.",
            reply_markup=keyboard([[("Errors and Causes", "opt:errors")], [("⬅ Back", "opt:back")]]))
    if data == "opt:back":
        editing.pop(k, None)
        return await query.edit_message_text("AnyMP3 Options", reply_markup=options_keyboard(k))
    if data == "opt:modes":
        return await query.edit_message_text(
            "Select encoding mode:",
            reply_markup=keyboard([[(( "✓ " if mode(k) == m else "") + m.upper(), f"mode:{m}")
                                   for m in MODES], [("⬅ Back", "opt:back")]]))
    if data.startswith("mode:"):
        selected = data.split(":", 1)[1]
        if selected not in MODES:
            return
        store.put(["mode", *k], selected)
        return await query.edit_message_text("Encoding mode saved.",
                                              reply_markup=options_keyboard(k))
    if data == "opt:custom":
        editing[k] = ("custom", mode(k))
        return await query.edit_message_text(
            f"Send a custom numeric {mode(k).upper()} level. /cancel exits.",
            reply_markup=keyboard([[("❌ Cancel", "opt:back")]]))
    if data == "opt:upload":
        current = store.get(["upload_type", *k], "auto")
        choices = [("auto", "Auto"), ("document", "Document")]
        return await query.edit_message_text(
            "Upload Type — choose how outputs are sent:",
            reply_markup=keyboard([[((("✓ " if current == value else "") + label),
                                     f"uploadtype:{value}")] for value, label in choices]
                                  + [[("⬅ Back", "opt:back")]]))
    if data.startswith("uploadtype:"):
        value = data.split(":", 1)[1]
        if value not in {"auto", "document"}:
            return
        store.put(["upload_type", *k], value)
        return await query.edit_message_text("Upload type saved.", reply_markup=options_keyboard(k))
    if data == "opt:captions":
        current = store.get(["caption_type", *k], "original")
        choices = [("original", "Original Caption"), ("specs", "File Specs"),
                   ("none", "No Caption")]
        return await query.edit_message_text(
            "Captions Types — choose output caption:",
            reply_markup=keyboard([[((("✓ " if current == value else "") + label),
                                     f"captiontype:{value}")] for value, label in choices]
                                  + [[("⬅ Back", "opt:back")]]))
    if data.startswith("captiontype:"):
        value = data.split(":", 1)[1]
        if value not in {"original", "specs", "none"}:
            return
        store.put(["caption_type", *k], value)
        return await query.edit_message_text("Caption type saved.",
                                              reply_markup=options_keyboard(k))
    if data == "opt:deletefiles":
        return await query.edit_message_text("Delete Files — select the number of recent bot messages:",
            reply_markup=keyboard([[("10", "delete:10"), ("24", "delete:24")],
                [("50", "delete:50"), ("100", "delete:100")], [("⬅ Back", "opt:back")]]))
    if data.startswith("delete:"):
        value = data.split(":", 1)[1]
        if value not in {"10", "24", "50", "100"}:
            return
        ok, failed = await delete_files.delete_recent(ctx.bot, k[0], int(value), query.message.message_id)
        return await query.edit_message_text(f"Deleted {ok} bot message(s). Could not delete {failed}; Telegram may restrict older messages.",
            reply_markup=keyboard([[("⬅ Back", "opt:back")]]))
    if data == "opt:editor":
        rows = []
        buttons = []
        for m in (*MODES, "m4a", "opus"):
            vals = values(k, m)
            buttons.extend((f"{m.upper()} · {v}", f"level:{m}:{i}") for i, v in enumerate(vals))
        rows.extend([buttons[i:i+2] for i in range(0, len(buttons), 2)])
        rows.append([("⬅ Back", "opt:back")])
        return await query.edit_message_text("Choose a level to edit:", reply_markup=keyboard(rows))
    if data.startswith("level:"):
        _, selected, index = data.split(":")
        editing[k] = ("level", selected, int(index))
        return await query.edit_message_text(
            f"Send the new numeric value for {selected.upper()}. /cancel exits the editor.",
            reply_markup=keyboard([[("❌ Cancel", "opt:back")]]))
    if data == "opt:clean":
        used, budget = managed_storage_usage(), storage_budget_bytes()
        return await query.edit_message_text(
            f"Managed cache: {used / 1048576:.1f} MB / {budget / 1048576:.1f} MB. "
            "Remove retained source cache? Active files will be protected.",
            reply_markup=keyboard([[("Yes, clean", "clean:yes"), ("No", "opt:back")]]))
    if data == "clean:yes":
        count, freed = clean_storage()
        return await query.edit_message_text(
            f"Storage cleaned: {count} cached file(s), {freed / 1048576:.1f} MB freed.")

    parts = data.split(":")
    if len(parts) < 2:
        return
    batch = batches.get(k)
    if not batch or batch["token"] != parts[1]:
        return await query.edit_message_text("Batch expired.")
    if parts[0] == "cancel":
        batches.pop(k, None)
        editing.pop(k, None)
        return await query.delete_message()
    if parts[0] == "duration":
        batch["duration_select"] = True
        return await query.edit_message_text("Duration: choose a level", reply_markup=menu(k, batch["token"], True))
    if parts[0] == "pick":
        _, token, selected_mode, raw_level = parts
        if selected_mode not in (*MODES, "opus", "m4a"):
            return
        if not batch.get("cut") and batch.get("duration_select"):
            editing[k] = ("duration", token, selected_mode, raw_level)
            return await query.edit_message_text("Send the time range as text: HH:MM:SS - HH:MM:SS\nExample: 00:02:11 - 00:03:00\n<code>00:00:00 - 00:00:00</code>", parse_mode="HTML")
        cut = batch.get("cut")
        files = list(batch["files"])
        batches.pop(k, None)
        await query.edit_message_text(f"🔃 Processing 0/{len(files)} ...   /cancel")
        task = ctx.application.create_task(
            process(k, ctx, files, selected_mode,
                    int(raw_level) if raw_level.isdigit() else 0, cut, query.message))
        tasks = processing_tasks.setdefault(k, set())
        tasks.add(task)
        def clear_task(done):
            current = processing_tasks.get(k)
            if current is not None:
                current.discard(done)
                if not current:
                    processing_tasks.pop(k, None)
        task.add_done_callback(clear_task)


async def text_handler(update, ctx):
    k = key(update)
    if not allowed(k) or k not in editing:
        return
    state = editing[k]
    value = (update.effective_message.text or "").strip()
    try:
        if state[0] == "user_add":
            if not is_admin(k):
                editing.pop(k, None)
                return
            if not value.isdigit() or int(value) <= 0:
                raise ValueError()
            uid = int(value)
            users = authorized_users()
            result = "This user is already authorized." if uid in users else f"User {uid} added."
            users.add(uid)
            save_users(users)
            editing.pop(k, None)
            return await update.effective_message.reply_text(result, reply_markup=users_keyboard())
        if state[0] == "custom":
            selected_mode = state[1]
            number = validate(selected_mode, value)
            levels = list(values(k, selected_mode))
            if number not in levels:
                levels.append(number)
                store.put(["levels", *k, selected_mode], levels)
            editing.pop(k, None)
            return await update.effective_message.reply_text(
                f"Custom {selected_mode.upper()} level {number} saved.",
                reply_markup=options_keyboard(k))
        if state[0] == "level":
            _, selected_mode, index = state
            number = validate(selected_mode, value)
            levels = list(values(k, selected_mode))
            levels[index] = number
            store.put(["levels", *k, selected_mode], levels)
            editing.pop(k, None)
            return await update.effective_message.reply_text(
                "Level updated.", reply_markup=options_keyboard(k))
        _, token, selected_mode, raw_level = state
        batch = batches.get(k)
        if not batch or batch["token"] != token:
            editing.pop(k, None)
            return await update.effective_message.reply_text("Batch expired.")
        if value.count("-") != 1:
            raise ValueError()
        start_text, end_text = value.split("-", 1)
        start, end = parse_time(start_text.strip()), parse_time(end_text.strip())
        if start == end:
            raise ValueError()
        start, end = sorted((start, end))
        batch["cut"] = (start, end)
        batch["duration_select"] = False
        editing.pop(k, None)
        status = await update.effective_message.reply_text(f"🔃 Processing 0/{len(batch['files'])} ... /cancel")
        files = list(batch["files"])
        batches.pop(k, None)
        task = ctx.application.create_task(process(k, ctx, files, selected_mode, int(raw_level), (start, end), status))
        tasks = processing_tasks.setdefault(k, set())
        tasks.add(task)
        task.add_done_callback(lambda done: tasks.discard(done))
    except (ValueError, TypeError, IndexError):
        await update.effective_message.reply_text("Invalid value. Try again, or use /cancel.")


async def post_init(application):
    global store
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    store = Store()
    authorized_users()
    delete_files.store = store
    commands = [
        BotCommand("start", "Start AnyMP3"),
        BotCommand("options", "Encoding settings"),
        BotCommand("monthly", "Railway usage"),
    ]
    await application.bot.set_my_commands(commands)
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    application.create_task(cache_cleanup_worker())


async def cache_cleanup_worker():
    while True:
        try:
            removed = cleanup_expired_cache()
            if removed:
                logger.info("Removed %s expired cached source(s)", removed)
        except Exception:
            logger.exception("Cache cleanup failed")
        await asyncio.sleep(10)


def main():
    if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing.")
    app = build_application()
    app.add_handler(TypeHandler(Update, delete_files.observe), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("monthly", monthly))
    app.add_handler(CommandHandler("options", options))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("again", again))
    app.add_handler(CommandHandler("reason", reason))
    app.add_handler(MessageHandler(filters.Regex(r"^/again_[0-9]+(?:@\w+)?(?:\s|$)"), indexed_again))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.Document.ALL | filters.AUDIO | filters.VIDEO |
                                   filters.VOICE | filters.VIDEO_NOTE, receive_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.run_polling(allowed_updates=["message", "callback_query"],
                    timeout=30, bootstrap_retries=-1, drop_pending_updates=False)


if __name__ == "__main__":
    main()
