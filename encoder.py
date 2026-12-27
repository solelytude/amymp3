import asyncio
import json
from pathlib import Path
from profiles import lame_args

async def run(*args):
    p = await asyncio.create_subprocess_exec(*map(str,args), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await p.communicate()
    if p.returncode: raise RuntimeError(err.decode(errors="replace")[-2000:])
    return out

async def info(path):
    return json.loads(await run("ffprobe","-v","error","-show_format","-show_streams","-of","json",path))

async def probe(path):
    data = await info(path)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if not audio: raise ValueError("No audio stream")
    duration = float(audio.get("duration") or data["format"].get("duration") or 0)
    if duration <= 0: raise ValueError("Unknown duration")
    return duration

def copy_tags(src, dest, mode):
    # Mutagen preserves native ID3 frames (including APIC, TXXX and lyrics).
    from mutagen import File
    from mutagen.id3 import ID3, ID3NoHeaderError
    from mutagen.easyid3 import EasyID3
    source = File(src)
    if source is None or not source.tags: return
    if mode in ("abr","vbr","cbr"):
        try:
            tags = ID3(src)
        except ID3NoHeaderError:
            tags = ID3()
            # Translate common Vorbis/MP4 fields through ffmpeg's ID3 mapping.
            try: tags = ID3(dest)
            except ID3NoHeaderError: pass
        tags.save(dest, v2_version=3)
    elif mode == "m4a":
        from mutagen.mp4 import MP4
        if isinstance(source, MP4):
            target = MP4(dest)
            target.tags = source.tags
            target.save()
    elif mode == "opus":
        from mutagen.oggopus import OggOpus
        if isinstance(source, OggOpus):
            target = OggOpus(dest)
            target.tags.clear()
            target.tags.update(source.tags)
            target.save()

async def convert(src, dest, mode, level=None, start=None, end=None):
    src, dest = Path(src), Path(dest)
    duration = await probe(src)
    if start is not None or end is not None:
        start = 0 if start is None else float(start)
        end = duration if end is None else float(end)
        if not 0 <= start < end <= duration + 0.05: raise ValueError("Invalid duration range")
        duration = min(end, duration) - start
    cut = []
    if start is not None: cut = ["-ss", str(start), "-t", str(duration)]
    wav = dest.with_suffix(".tmp.wav")
    raw = dest.with_suffix(".raw.mp3")
    try:
        if mode in ("abr","vbr","cbr"):
            await run("ffmpeg","-v","error","-y","-i",src,*cut,"-map","0:a:0","-vn","-c:a","pcm_s16le",wav)
            await run("lame","--silent",*lame_args(mode,level),wav,raw)
            await run("ffmpeg","-v","error","-y","-i",raw,"-i",src,"-map","0:a:0","-map_metadata","1","-c:a","copy","-id3v2_version","3",dest)
        else:
            codec = {"opus":"libopus","m4a":"aac"}[mode]
            await run("ffmpeg","-v","error","-y","-i",src,*cut,"-map","0:a:0","-map_metadata","0","-vn","-c:a",codec,"-b:a","192k",dest)
        copy_tags(src, dest, mode)
        actual = await probe(dest)
        if abs(actual-duration) > 0.25: raise ValueError(f"Duration mismatch: {duration:.3f}s vs {actual:.3f}s")
        return duration, actual
    finally:
        wav.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
