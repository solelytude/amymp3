"""Choose Telegram's native media upload method or force a document."""


async def send_output(bot, chat_id, upload, mode, upload_type, caption, parse_mode, reply_parameters, thumbnail=None):
    common = dict(chat_id=chat_id, caption=caption, parse_mode=parse_mode,
                  reply_parameters=reply_parameters, read_timeout=600, write_timeout=600,
                  connect_timeout=60, pool_timeout=60)
    if upload_type == "document":
        upload.mimetype = "application/octet-stream"
        return await bot.send_document(document=upload, disable_content_type_detection=True, **common)
    if mode == "opus":
        upload.mimetype = "audio/ogg"
        return await bot.send_voice(voice=upload, **common)
    upload.mimetype = "audio/mp4" if mode == "m4a" else "audio/mpeg"
    if thumbnail is not None:
        common["thumbnail"] = thumbnail
    return await bot.send_audio(audio=upload, **common)
