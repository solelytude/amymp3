import asyncio
import json
import os
import shlex
import logging
from pathlib import Path
from profiles import lame_args

logger = logging.getLogger("anymp3.encoder")


def encoding_settings(mode, level):
    """Return the effective codec options used for the selected output profile."""
    if mode in ("abr", "vbr", "cbr"):
        return shlex.join(lame_args(mode, level))
    if mode == "opus":
        return f"-c:a libopus -b:a {int(level or 192)}k"
    if mode == "m4a":
        return f"-c:a aac -b:a {int(level or 192)}k"
    return "Unknown"

async def run(*args, timeout=None):
    p = await asyncio.create_subprocess_exec(*map(str,args), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    limit = float(timeout or os.getenv("ANYMP3_FFMPEG_TIMEOUT_SECONDS", "3600"))
    try:
        out, err = await asyncio.wait_for(p.communicate(), timeout=limit)
    except asyncio.TimeoutError as exc:
        p.kill()
        await p.communicate()
        raise TimeoutError(f"Media process timed out after {limit:.0f} seconds") from exc
    except asyncio.CancelledError:
        if p.returncode is None:
            p.kill()
        await p.communicate()
        raise
    if p.returncode:
        raise RuntimeError(err.decode(errors="replace")[-2000:])
    return out

async def info(path):
    return json.loads(await run("ffprobe","-v","error","-show_format","-show_streams","-of","json",path, timeout=120))

async def run_mp3_pipeline(src, raw, mode, level, cut):
    """Stream decoded PCM directly from FFmpeg into LAME without a disk-sized WAV."""
    read_fd, write_fd = os.pipe()
    ffmpeg = None
    lame = None
    try:
        ffmpeg_cmd = [
            "ffmpeg", "-v", "error", "-y", "-i", str(src), *cut,
            "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
        ]
        logger.info("MP3 decode command: %s", shlex.join(ffmpeg_cmd))
        ffmpeg = await asyncio.create_subprocess_exec(
            *ffmpeg_cmd, stdout=write_fd, stderr=asyncio.subprocess.PIPE)
        os.close(write_fd)
        write_fd = None
        lame_cmd = ["lame", "--silent", *lame_args(mode, level), "-", str(raw)]
        logger.info(
            "MP3 encoder parameters: mode=%s level=%s argv=%s",
            mode, level, shlex.join(lame_cmd),
        )
        lame = await asyncio.create_subprocess_exec(
            *lame_cmd, stdin=read_fd, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE)
        os.close(read_fd)
        read_fd = None
        timeout = float(os.getenv("ANYMP3_FFMPEG_TIMEOUT_SECONDS", "3600"))
        try:
            ff_result, lame_result = await asyncio.wait_for(
                asyncio.gather(ffmpeg.communicate(), lame.communicate()), timeout=timeout)
        except asyncio.TimeoutError as exc:
            for process in (ffmpeg, lame):
                if process and process.returncode is None:
                    process.kill()
            await asyncio.gather(
                *(process.communicate() for process in (ffmpeg, lame) if process),
                return_exceptions=True)
            raise TimeoutError(f"Media pipeline timed out after {timeout:.0f} seconds") from exc
        ff_error = ff_result[1].decode(errors="replace")[-2000:]
        lame_error = lame_result[1].decode(errors="replace")[-2000:]
        if ffmpeg.returncode:
            raise RuntimeError(ff_error or f"FFmpeg decode failed ({ffmpeg.returncode})")
        if lame.returncode:
            raise RuntimeError(lame_error or f"LAME encode failed ({lame.returncode})")
    except asyncio.CancelledError:
        for process in (ffmpeg, lame):
            if process and process.returncode is None:
                process.kill()
        await asyncio.gather(
            *(process.communicate() for process in (ffmpeg, lame) if process),
            return_exceptions=True)
        raise
    except Exception:
        for process in (ffmpeg, lame):
            if process and process.returncode is None:
                process.kill()
        await asyncio.gather(
            *(process.communicate() for process in (ffmpeg, lame) if process),
            return_exceptions=True)
        raise
    finally:
        for fd in (read_fd, write_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass



async def probe(path):
    data = await info(path)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if not audio: raise ValueError("No audio stream")
    duration = float(audio.get("duration") or data["format"].get("duration") or 0)
    if duration <= 0: raise ValueError("Unknown duration")
    return duration

def copy_tags(src, dest, mode):
    """Copy container metadata without remuxing the encoded MP3 audio frames."""
    from mutagen import File
    from mutagen.id3 import (
        ID3, APIC, TIT2, TPE1, TPE2, TALB, TCON, TDRC, TRCK, TPOS, COMM,
    )
    from mutagen.mp4 import MP4, MP4Cover
    from mutagen.oggopus import OggOpus
    import base64

    source = File(src)
    if source is None or not source.tags:
        return

    if mode in ("abr", "vbr", "cbr"):
        # ID3.save edits only the leading ID3 tag; unlike FFmpeg stream-copy
        # remuxing, it leaves MPEG frames and LAME/Xing gapless data intact.
        if isinstance(source.tags, ID3):
            tags = ID3(src)
        else:
            tags = ID3()
            mapping = {
                "title": TIT2, "artist": TPE1, "albumartist": TPE2,
                "album_artist": TPE2, "album": TALB, "genre": TCON,
                "date": TDRC, "year": TDRC, "tracknumber": TRCK,
                "track": TRCK, "discnumber": TPOS, "disc": TPOS,
            }
            if isinstance(source, MP4):
                values = {
                    "title": source.tags.get("\xa9nam"),
                    "artist": source.tags.get("\xa9ART"),
                    "albumartist": source.tags.get("aART"),
                    "album": source.tags.get("\xa9alb"),
                    "genre": source.tags.get("\xa9gen"),
                    "date": source.tags.get("\xa9day"),
                    "tracknumber": source.tags.get("trkn"),
                    "discnumber": source.tags.get("disk"),
                }
                for key, value in values.items():
                    if not value:
                        continue
                    if key in ("tracknumber", "discnumber"):
                        number = value[0][0] if isinstance(value[0], tuple) else value[0]
                        total = value[0][1] if isinstance(value[0], tuple) else 0
                        text = f"{number}/{total}" if total else str(number)
                    else:
                        text = str(value[0] if isinstance(value, list) else value)
                    tags.add(mapping[key](encoding=3, text=text))
                comment = source.tags.get("\xa9cmt")
                if comment:
                    tags.add(COMM(encoding=3, lang="eng", desc="",
                                  text=str(comment[0] if isinstance(comment, list) else comment)))
                for i, cover in enumerate(source.tags.get("covr", [])):
                    mime = ("image/png" if cover.imageformat == MP4Cover.FORMAT_PNG
                            else "image/jpeg")
                    tags.add(APIC(encoding=3, mime=mime, type=3,
                                  desc=str(i), data=bytes(cover)))
            else:
                # Vorbis/Opus comments use plain text keys.
                for key, frame in mapping.items():
                    value = source.tags.get(key)
                    if value:
                        tags.add(frame(encoding=3, text=[str(x) for x in value]))
                if isinstance(source, OggOpus):
                    from mutagen.flac import Picture
                    for i, encoded in enumerate(source.tags.get("metadata_block_picture", [])):
                        try:
                            pic = Picture(base64.b64decode(encoded))
                            tags.add(APIC(encoding=3, mime=pic.mime, type=pic.type,
                                          desc=str(i), data=pic.data))
                        except (ValueError, TypeError):
                            logger.warning("Skipping unreadable embedded Opus picture %s", i)
        if tags:
            tags.save(dest, v2_version=3)
    elif mode == "m4a":
        target = MP4(dest)
        if isinstance(source, MP4):
            target.tags = source.tags
        elif isinstance(source.tags, ID3):
            covers = source.tags.getall("APIC")
            if covers:
                target.tags["covr"] = [
                    MP4Cover(x.data, imageformat=MP4Cover.FORMAT_PNG
                             if x.mime == "image/png" else MP4Cover.FORMAT_JPEG)
                    for x in covers
                ]
        target.save()
    elif mode == "opus":
        target = OggOpus(dest)
        if isinstance(source, OggOpus):
            target.tags.clear()
            target.tags.update(source.tags)
        elif isinstance(source.tags, ID3):
            from mutagen.flac import Picture
            for cover in source.tags.getall("APIC"):
                pic = Picture()
                pic.type = cover.type
                pic.mime = cover.mime
                pic.data = cover.data
                target.tags.setdefault("metadata_block_picture", []).append(
                    base64.b64encode(pic.write()).decode("ascii"))
        target.save()

MAX_INPUT_BYTES = 2000 * 1024 * 1024
MAX_OUTPUT_BYTES = 2000 * 1024 * 1024


async def convert(src, dest, mode, level=None, start=None, end=None, cover_policy='original'):
    src, dest = Path(src), Path(dest)
    if src.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("Input exceeds the 2000 MiB Local Bot API limit.")
    duration = await probe(src)
    if start is not None or end is not None:
        start = 0 if start is None else float(start)
        end = duration if end is None else float(end)
        if not 0 <= start < end <= duration + 0.05: raise ValueError("Invalid duration range")
        duration = min(end, duration) - start
    cut = []
    if start is not None: cut = ["-ss", str(start), "-t", str(duration)]
    raw = dest.with_suffix(".raw.mp3")
    try:
        if mode in ("abr", "vbr", "cbr"):
            raw.unlink(missing_ok=True)
            await run_mp3_pipeline(src, raw, mode, level, cut)
            # Avoid a second FFmpeg remux: it can rewrite/drop Xing/LAME gapless data.
            raw.replace(dest)
        else:
            codec = {"opus":"libopus","m4a":"aac"}[mode]
            await run("ffmpeg","-v","error","-y","-i",src,*cut,"-map","0:a:0","-map_metadata","0","-vn","-c:a",codec,"-b:a",f"{int(level or 192)}k",dest)
        copy_tags(src, dest, mode)
        from output_options import apply_cover
        apply_cover(dest, cover_policy)
        if dest.stat().st_size > MAX_OUTPUT_BYTES:
            raise ValueError("Output exceeds the 2000 MiB Local Bot API limit.")
        actual = await probe(dest)
        if abs(actual-duration) > 0.25: raise ValueError(f"Duration mismatch: {duration:.3f}s vs {actual:.3f}s")
        return duration, actual
    finally:
        raw.unlink(missing_ok=True)


async def measure_convert(src, dest, mode, level=None, start=None, end=None, cover_policy='original'):
    """Measure wall time, CPU utilization (one core = 100%) and sampled RSS."""
    import resource
    import time
    def cpu():
        a = resource.getrusage(resource.RUSAGE_SELF)
        b = resource.getrusage(resource.RUSAGE_CHILDREN)
        return a.ru_utime + a.ru_stime + b.ru_utime + b.ru_stime
    def rss():
        # Linux /proc includes live children; sample their resident memory.
        seen = set()
        def visit(pid):
            if pid in seen: return 0
            seen.add(pid)
            try:
                status = Path(f"/proc/{pid}/status").read_text()
                import re
                match = re.search(r"^VmRSS:\s+(\d+)", status, re.M)
                total = int(match.group(1)) if match else 0
                children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
                return total + sum(visit(int(child)) for child in children)
            except (OSError, ValueError):
                return 0
        return visit(os.getpid())
    peak = 0
    async def sample():
        nonlocal peak
        while True:
            peak = max(peak, rss())
            await asyncio.sleep(0.1)
    wall, before = time.monotonic(), cpu()
    sampler = asyncio.create_task(sample())
    try:
        result = await convert(src, dest, mode, level, start, end, cover_policy)
    finally:
        peak = max(peak, rss())
        sampler.cancel()
        try:
            await sampler
        except asyncio.CancelledError:
            pass
    elapsed = time.monotonic() - wall
    return *result, {"encoding_time": elapsed, "cpu_avg": 100 * (cpu() - before) / max(elapsed, 0.001), "ram_peak": peak / 1024, "encoding_settings": encoding_settings(mode, level)}

async def specs_caption(path, metrics):
    data = await info(path)
    fmt = data.get("format", {})
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    tags = {str(k).lower(): str(v) for k, v in fmt.get("tags", {}).items()}
    tags.update({str(k).lower(): str(v) for k, v in audio.get("tags", {}).items()})
    lines = []
    for key in ("artist", "title", "album", "album_artist", "genre", "date", "track", "comment"):
        if tags.get(key):
            lines.append(f"{key.replace('_', ' ').title()}: {tags[key]}")
    duration = float(audio.get("duration") or fmt.get("duration") or 0)
    seconds = round(duration)
    lines.append(f"Duration: {seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}")
    bitrate = audio.get("bit_rate") or fmt.get("bit_rate")
    if bitrate:
        lines.append(f"Bitrate: {float(bitrate)/1000:.1f} kbps")
    for key, label in (("codec_name", "Codec"), ("sample_rate", "Sample rate"), ("channels", "Channels")):
        if audio.get(key): lines.append(f"{label}: {audio[key]}")
    lines.append(f"Encoding settings: {metrics.get('encoding_settings', 'Unknown')}")
    lines.extend([f"Encoding time: {metrics['encoding_time']:.2f} s",
                  f"CPU avg: {metrics['cpu_avg']:.1f}%",
                  f"RAM peak: {metrics['ram_peak']:.1f} MiB"])
    return "\n".join(lines)
