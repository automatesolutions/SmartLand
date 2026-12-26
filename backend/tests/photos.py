"""Real test photos made with Pillow: a picture with enough detail for dHash, and the EXIF
that phones, editors, and Messenger forwards leave in a file"""

import io
import random
from fractions import Fraction

from PIL import Image, ImageDraw

TAGS = {"make": 0x010F, "model": 0x0110, "software": 0x0131}


def scene(seed: int = 1, size: tuple[int, int] = (480, 360)) -> Image.Image:
    """A made-up lot: sky, ground, and shapes placed by `seed`, so each seed is a different picture"""
    rng = random.Random(seed)
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    horizon = rng.randint(h // 3, 2 * h // 3)
    for y in range(h):
        sky = y < horizon
        d.line([(0, y), (w, y)], fill=(90 + y // 4, 150 + y // 8, 230) if sky else (60 + y // 6, 120 + y // 10, 40))
    for _ in range(14):
        x, y = rng.randint(0, w), rng.randint(0, h)
        r = rng.randint(w // 20, w // 6)
        d.ellipse([x - r, y - r, x + r, y + r], fill=tuple(rng.randint(0, 255) for _ in range(3)))
    for _ in range(8):
        x, y = rng.randint(0, w), rng.randint(0, h)
        d.rectangle([x, y, x + rng.randint(10, w // 4), y + rng.randint(10, h // 4)], fill=tuple(rng.randint(0, 255) for _ in range(3)))
    return img


def _dms(value: float) -> tuple:
    value = abs(value)
    deg = int(value)
    minutes = int((value - deg) * 60)
    seconds = round(((value - deg) * 60 - minutes) * 60 * 10000)
    return (Fraction(deg), Fraction(minutes), Fraction(seconds, 10000))


def encode(img: Image.Image, fmt: str = "JPEG", quality: int = 92, gps: tuple[float, float] | None = None, taken_at: str | None = None, **tags) -> bytes:
    """The picture as a file. `tags`: make, model, software. `gps`: (lat, lon). `taken_at`:
    "YYYY:MM:DD HH:MM:SS", as cameras write DateTimeOriginal."""
    exif = Image.Exif()
    for k, v in tags.items():
        exif[TAGS[k]] = v
    if taken_at:
        exif.get_ifd(0x8769)[0x9003] = taken_at
    if gps:
        g = exif.get_ifd(0x8825)
        g[1], g[2] = ("N" if gps[0] >= 0 else "S"), _dms(gps[0])
        g[3], g[4] = ("E" if gps[1] >= 0 else "W"), _dms(gps[1])
    out = io.BytesIO()
    params = {"quality": quality} if fmt in ("JPEG", "WEBP") else {}
    if tags or gps or taken_at:
        params["exif"] = exif.tobytes()
    img.save(out, format=fmt, **params)
    return out.getvalue()


def jpeg(seed: int = 1, **kw) -> bytes:
    return encode(scene(seed), **kw)
