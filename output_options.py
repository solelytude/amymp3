"""Output naming and embedded artwork policies."""
from pathlib import Path
from io import BytesIO
import base64
import re
from mutagen import File
from mutagen.id3 import ID3, APIC
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.flac import Picture


def _first(value):
    if isinstance(value, (list, tuple)):
        return _first(value[0]) if value else ""
    return str(value) if value is not None else ""


def output_name(src, original, ext, pattern):
    fallback = (Path(original).stem or "audio") + ext
    if pattern == "original":
        return fallback
    media = File(src)
    tags = media.tags if media and media.tags else {}
    if isinstance(tags, ID3):
        artist, title, number = (_first(tags.get(k)) for k in ("TPE1", "TIT2", "TRCK"))
    elif isinstance(media, MP4):
        artist, title, number = (_first(tags.get(k)) for k in ("\xa9ART", "\xa9nam", "trkn"))
    else:
        artist, title, number = (_first(tags.get(k)) for k in ("artist", "title", "tracknumber"))
    number = number.split("/")[0].strip()
    parts = (artist, title) if pattern == "artist" else (number, title)
    if not all(parts):
        return fallback
    def safe(s):
        return re.sub(r'[\\\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .")
    parts = [safe(s) for s in parts]
    if not all(parts):
        return fallback
    name = " - ".join(parts)
    # Telegram filenames and local filesystems have byte-length limits.
    while len((name + ext).encode("utf-8")) > 240:
        name = name[:-1]
    return name + ext


def resize_cover(data):
    from PIL import Image, ImageOps
    with Image.open(BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image)
        w, h = image.size
        if max(w, h) <= 600:
            return None
        scale = 600 / max(w, h)
        size = (max(1, int(w * scale)), max(1, int(h * scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")
        out = BytesIO()
        image.save(out, format="JPEG", quality=80)
        return out.getvalue()


def apply_cover(path, policy):
    if policy == "original":
        return
    if policy not in ("600p", "none"):
        raise ValueError("Invalid cover policy")
    media = File(path)
    if not media or media.tags is None:
        return
    tags = media.tags
    if isinstance(tags, ID3):
        covers = tags.getall("APIC")
        if not covers:
            return
        tags.delall("APIC")
        if policy == "600p":
            for cover in covers:
                data = resize_cover(cover.data)
                if data is not None:
                    cover.data, cover.mime = data, "image/jpeg"
                tags.add(cover)
    elif isinstance(media, MP4):
        covers = tags.pop("covr", [])
        if not covers:
            return
        if policy == "600p":
            result = []
            for cover in covers:
                data = resize_cover(bytes(cover))
                result.append(MP4Cover(data, imageformat=MP4Cover.FORMAT_JPEG) if data is not None else cover)
            tags["covr"] = result
    elif isinstance(media, OggOpus):
        covers = tags.pop("metadata_block_picture", [])
        if not covers:
            return
        if policy == "600p":
            result = []
            for encoded in covers:
                pic = Picture(base64.b64decode(encoded))
                data = resize_cover(pic.data)
                if data is not None:
                    pic.data, pic.mime = data, "image/jpeg"
                    from PIL import Image
                    with Image.open(BytesIO(data)) as image:
                        pic.width, pic.height = image.size
                    pic.depth, pic.colors = 24, 0
                    encoded = base64.b64encode(pic.write()).decode("ascii")
                result.append(encoded)
            tags["metadata_block_picture"] = result
    else:
        raise ValueError("Unsupported output format for cover art")
    media.save()


def telegram_thumbnail(path):
    """Return a Telegram-compatible JPEG thumbnail from the output's embedded artwork."""
    media = File(path)
    if not media or not media.tags:
        return None
    data = None
    if isinstance(media.tags, ID3):
        covers = media.tags.getall("APIC")
        if covers:
            data = covers[0].data
    elif isinstance(media, MP4):
        covers = media.tags.get("covr", [])
        if covers:
            data = bytes(covers[0])
    if not data:
        return None
    from PIL import Image, ImageOps
    try:
        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((320, 320), Image.Resampling.LANCZOS)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            for quality in (85, 75, 65, 55, 45):
                out = BytesIO()
                image.save(out, format="JPEG", quality=quality, optimize=True)
                payload = out.getvalue()
                if len(payload) <= 200 * 1024:
                    return payload
    except Exception:
        return None
    return None
