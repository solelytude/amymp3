# AnyMP3
Telegram batch audio converter. Send audio or video files together; after a short quiet period one menu shows the count and total size. Files are processed sequentially. Results are sent as documents with original captions and a per-file duration/size report.

- MP3: LAME 3.100, ABR (default 144), VBR or CBR. Change the mode and edit numeric levels in /options.
- Opus and M4A: 192 kbps.
- Duration: enter a start-end range in seconds or HH:MM:SS, then choose a format. The same range applies to every file in the batch; invalid ranges fail individually.
- /again <output message ID>, or reply to an output with /again, reuses its original. References and settings persist in SQLite under DATA_DIR (default data); mount a Railway volume there to survive redeployments.
- Native MP3 ID3 tags (including custom frames and artwork) are retained. Common cross-format tags are mapped by FFmpeg; artwork is transferred where supported. Format-specific tags cannot always be represented in another format.

## Deployment
Deploy this repository separately on Railway using the Dockerfile. Railway detects `.env.example` in the repository and offers its variables under Variables → Suggested Variables. Import them, then set TELEGRAM_BOT_TOKEN to the bot token. The token must be entered privately, never committed. Optionally set ALLOWED_USER_IDS to comma-separated numeric Telegram user IDs (empty permits everyone). Attach a Railway volume at /app/data for persistence; DATA_DIR defaults to /app/data in the container. Docker defaults do not create dashboard variables automatically; import the suggestions to create dashboard entries. The default Telegram Bot API has file size limits; large files require a compatible local Bot API deployment and corresponding client configuration.
