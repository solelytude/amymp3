# AnyMP3

Telegram batch audio converter. Send audio or video files together; after a short quiet period one menu shows the count and total size. Files are processed sequentially. Results are sent using the selected Upload Type (Auto by default) with the selected caption and a per-file duration/size report.

- MP3: LAME 3.100, ABR (default 144), VBR or CBR. Change the mode, add custom levels, and edit numeric levels in /options.
- Opus and M4A: 192 kbps.
- Duration: enter a start-end range in seconds or HH:MM:SS, then choose a format.
- /again <output message ID> reuses its original. References, caption preferences, and settings persist in SQLite under DATA_DIR; mount a Railway volume at /app/data for persistence.
- /cancel stops selection, editing, queued batches, or active encoding.
- /options includes Levels Editor, Encoding Mode, Clean Storage, Delete Files, Cover Art, Output File Name, Caption Type, Upload Type, Manage Users (admins), Help, and Close. Caption modes are Original Caption, File Specs, and No Caption. Upload Type defaults to Auto (Telegram audio/voice); Document always sends files as documents.
- Native MP3 ID3 tags (including custom frames and artwork) are retained where the output format supports them. Embedded MP3/M4A artwork is also sent as Telegram's separate audio thumbnail when Auto upload is selected.

## Local Telegram Bot API

AnyMP3 now uses the same self-hosted architecture as AnyMedia. The Docker image builds the official tdlib/telegram-bot-api server from source. At startup, run_bots.py launches it in --local mode on 127.0.0.1:8081, waits for readiness, and only then starts the bot. The API server is private to the container; no public Railway domain or extra service is needed. The Python client routes both Bot API requests and file downloads through this local server.

Local mode removes the cloud Bot API's 20 MiB download limit and supports uploads up to 2000 MB. Practical limits still depend on Railway memory, temporary disk, storage, processing time, and Telegram's current limits.

## Railway setup

Deploy this repository as a Dockerfile service on Railway and set these variables privately:

- TELEGRAM_BOT_TOKEN: token from @BotFather.
- TELEGRAM_API_ID and TELEGRAM_API_HASH: application credentials from https://my.telegram.org/apps. Reuse the credentials already used by AnyMedia; these are not the bot token.
- ALLOWED_USER_IDS: optional comma-separated numeric Telegram user IDs. Empty allows everyone.
- DATA_DIR: defaults to /app/data; mount a Railway volume there if SQLite settings must survive redeploys.
- TELEGRAM_BOT_API_BASE_URL: optional; defaults to http://127.0.0.1:8081. Do not expose this port publicly.
- ANYMP3_STORAGE_BUDGET_BYTES: optional managed source-cache budget; defaults to 1 GiB. This is an application cache budget, not Railway's volume quota.
- ANYMP3_CACHE_TTL_SECONDS: optional source-cache retention; defaults to 3600 seconds (60 minutes), with a minimum of 3600 seconds.
- ANYMP3_FFMPEG_TIMEOUT_SECONDS: optional media-process timeout; defaults to 3600 seconds.

One-time migration for an existing bot: before the first deployment using the local server, stop the bot and call the cloud Bot API logOut method for this bot token exactly once:
https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/logOut
The response should contain "ok": true. Then deploy the local-server version. Do not run the same token against cloud and local Bot API servers simultaneously. Telegram may impose a short transition period after logout; if the local server reports that the token is still active elsewhere, wait and restart the Railway deployment.

The Local Bot API server working directory is /tmp/telegram-api (ephemeral). The bot's SQLite database remains under DATA_DIR.

## Build and tests

The first Railway build compiles the official Telegram Bot API C++ server and can take longer and consume more build resources than a normal Python-only deployment. GitHub Actions runs unit tests and a Docker image build. A successful CI run does not replace the first live Railway deployment test.

## Environment variables

- TELEGRAM_BOT_TOKEN — required BotFather token.
- TELEGRAM_API_ID and TELEGRAM_API_HASH — required credentials for the Local Bot API server.
- TELEGRAM_BOT_API_BASE_URL — local API base URL; defaults to http://127.0.0.1:8081.
- ALLOWED_USER_IDS — comma-separated numeric Telegram user IDs; empty allows everyone.
- DATA_DIR — defaults to /app/data.

Never commit bot tokens, API hashes, or other credentials.

## Commands

- /start — Start AnyMP3.
- /options — Change MP3 mode and numeric quality levels.
- /again <output message ID> — Reuse the original source for a previous output.

## Persistent storage

The SQLite database is stored under /app/data. Without a mounted Railway volume it may be lost when the container is replaced or redeployed. Attach a volume to /app/data if settings and original-file references must persist.

## Batch controls

Use /again to restore the last batch, or /again_<source message ID> from an output caption to restore one source. /reason explains failures from the last batch. /cancel stops pending processing. Source cache retention defaults to 60 minutes; Clean Storage removes inactive cached sources. Encoded temporary files are removed after upload or failure. Delete Files removes recent tracked bot messages (10, 24, 50 or 100), subject to Telegram deletion limits. Opus and AAC bitrates can be edited in Levels Editor.
