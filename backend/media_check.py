"""What a photo or video says about where it came from. See docs/business-suite.md, section 11.

No outside service and no guessing: this reads what the file itself declares.
- AI labels: generators from OpenAI, Google, Adobe, Microsoft, and others mark their output with
  the IPTC term "trainedAlgorithmicMedia" (often inside a C2PA Content Credential), and some
  write their name or settings into the file.
- Editing apps: Photoshop, Lightroom, Snapseed, Canva, and others write their name in EXIF.
- Camera: the phone or camera's make and model in EXIF.

A file with none of these tells us nothing either way, so it's "can't verify", never "real".
Anyone can strip these labels, which is why photos taken with SmartLand's own camera
(source "camera") are the ones that get the "Taken in SmartLand" badge.
"""

import re
import struct

# The IPTC digital source types for media made or changed by AI
AI_MADE = b"trainedAlgorithmicMedia"
AI_EDITED = b"compositeWithTrainedAlgorithmicMedia"
# Names generators write into their files
AI_NAMES = (b"Midjourney", b"DALL-E", b"DALL\xc2\xb7E", b"Stable Diffusion", b"NovelAI", b"Firefly", b"Imagen", b"Leonardo.Ai", b"ChatGPT")
EDITORS = (
    "Photoshop", "Lightroom", "Snapseed", "Canva", "GIMP", "PicsArt", "Picsart", "Meitu", "Facetune", "VSCO",
    "Fotor", "Remini", "Pixelmator", "Affinity", "Luminar", "PhotoDirector", "Lensa", "BeautyPlus", "CapCut", "InShot",
)
SCAN_HEAD = 512 * 1024
SCAN_TAIL = 128 * 1024


def _scan_window(data: bytes) -> bytes:
    return data if len(data) <= SCAN_HEAD + SCAN_TAIL else data[:SCAN_HEAD] + data[-SCAN_TAIL:]


def _exif_ifd0(data: bytes) -> dict[int, str]:
    """ASCII tags from a JPEG's first EXIF directory: 0x010F make, 0x0110 model, 0x0131 software"""
    out: dict[int, str] = {}
    if not data.startswith(b"\xff\xd8"):
        return out
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker, length = data[i + 1], struct.unpack(">H", data[i + 2 : i + 4])[0]
        seg = data[i + 4 : i + 2 + length]
        if marker == 0xE1 and seg.startswith(b"Exif\x00\x00"):
            tiff = seg[6:]
            try:
                end = "<" if tiff[:2] == b"II" else ">"
                ifd = struct.unpack(end + "I", tiff[4:8])[0]
                count = struct.unpack(end + "H", tiff[ifd : ifd + 2])[0]
                for n in range(min(count, 200)):
                    e = ifd + 2 + n * 12
                    tag, kind, num = struct.unpack(end + "HHI", tiff[e : e + 8])
                    if kind != 2 or tag not in (0x010F, 0x0110, 0x0131):
                        continue
                    raw = tiff[e + 8 : e + 12] if num <= 4 else tiff[struct.unpack(end + "I", tiff[e + 8 : e + 12])[0] :][:num]
                    out[tag] = raw.split(b"\x00")[0].decode("latin-1").strip()[:80]
            except (struct.error, IndexError):
                pass
            return out
        if marker == 0xDA:  # Image data starts; no more headers
            break
        i += 2 + length
    return out


def inspect(data: bytes) -> dict:
    """{"label": "ai" | "ai_edited" | "edited" | "camera" | "unknown", "detail": str | None}"""
    window = _scan_window(data)
    if AI_EDITED in window:
        return {"label": "ai_edited", "detail": "Its file says it was changed with AI"}
    if AI_MADE in window:
        return {"label": "ai", "detail": "Its file says it was made with AI"}
    for name in AI_NAMES:
        if name in window:
            return {"label": "ai", "detail": f"Its file names {name.decode('utf-8', 'replace')}"}
    # Stable Diffusion tools write their settings into PNG text
    if data.startswith(b"\x89PNG") and re.search(rb"tEXt(parameters|prompt)\x00", window):
        return {"label": "ai", "detail": "Its file holds AI image settings"}

    tags = _exif_ifd0(data)
    software = tags.get(0x0131, "")
    for editor in EDITORS:
        if editor.lower() in software.lower():
            return {"label": "edited", "detail": f"Edited with {editor}"}
    if editor_hit := next((e for e in EDITORS if e.encode() in window), None):
        return {"label": "edited", "detail": f"Edited with {editor_hit}"}
    camera = " ".join(v for v in (tags.get(0x010F), tags.get(0x0110)) if v)
    if camera:
        return {"label": "camera", "detail": camera}
    return {"label": "unknown", "detail": None}
