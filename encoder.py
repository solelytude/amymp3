import asyncio
import json
from pathlib import Path
from profiles import lame_args

async def run(*args):
    p = await asyncio.create_subprocess_exec(*map(str,args), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await p.communicate()
    if p.returncode: raise RuntimeError(err.decode(errors="replace")[-2000:])
    return out

async def probe(path):
    data = json.loads(await run("ffprobe","-v","error","-show_format","-show_streams","-of","json",path))
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if not audio: raise ValueError("No audio stream")
    duration = float(audio.get("duration") or data["format"].get("duration") or 0)
    if duration <= 0: raise ValueError("Unknown duration")
    return duration

async def convert(src, dest, mode, level=None):
    src, dest = Path(src), Path(dest)
    duration = await probe(src)
    wav = dest.with_suffix(".tmp.wav")
    raw = dest.with_suffix(".raw.mp3")
    try:
        if mode in ("abr","vbr","cbr"):
            await run("ffmpeg","-v","error","-y","-i",src,"-map","0:a:0","-vn","-c:a","pcm_s16le",wav)
            await run("lame","--silent",*lame_args(mode,level),wav,raw)
            await run("ffmpeg","-v","error","-y","-i",raw,"-i",src,"-map","0:a:0","-map_metadata","1","-c:a","copy","-id3v2_version","3",dest)
        else:
            codec = {"opus":"libopus","m4a":"aac"}[mode]
            await run("ffmpeg","-v","error","-y","-i",src,"-map","0:a:0","-map_metadata","0","-vn","-c:a",codec,"-b:a","192k",dest)
        actual = await probe(dest)
        if abs(actual-duration) > 0.25: raise ValueError(f"Duration mismatch: {duration:.3f}s vs {actual:.3f}s")
        return duration, actual
    finally:
        wav.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
