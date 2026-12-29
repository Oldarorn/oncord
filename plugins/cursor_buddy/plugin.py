# SPDX-License-Identifier: GPL-3.0-or-later
# The idea is from Equicord's CursorBuddy by Ven, adryd, nexpid and ZcraftElite,
# GPL-3.0-or-later, Copyright (c) 2026 Vendicated and contributors.
"""A small cat or the user's own picture runs after the mouse pointer. The drawing is Oneko's
(preload/native/follower.h). The chosen picture is kept as a WebP, and its name is part of the figure's
value, so native.c knows its address."""

import contextlib
import hashlib
import io
import re
import threading

from mitmproxy import http

import file_picker
from files import retry
from logs import log, what
from oncord_api import data_dir, define_settings, notify
from oncord_native import write_state

NAME = "CursorBuddy"
DESCRIPTION = "Adds a small cat or your own picture that follows your mouse"
CATEGORY = "Appearance"
NATIVE = True
RESTART_NEEDED = False

FOLDER = data_dir() / "cursor-buddy"
ADDRESS = re.compile(r"/oncord/cursor-buddy/([0-9a-f]{16})\.webp")
ENDINGS = (".png", ".gif")
MOST_BYTES = 10 * 1024 * 1024
MOST_PIXELS = 2048  # on each side
MOST_FRAMES = 100  # the rest of a longer GIF is left out
SIDE = 192  # px kept: the biggest size on a screen at 200 %
PIXEL_ART = 64  # up to this many px it's enlarged without blur

TOO_BIG = "That picture is too big. It can have up to 10 MB and 2048 pixels on each side"
NOT_ONE = "oncord can't read that file. Choose a PNG or a GIF"
NO_WINDOW = "Couldn't open a window to pick a file. On Linux it needs a desktop portal, zenity or kdialog"


class Refused(Exception):
    """Its text is for the user."""


def picture_file():
    """The chosen picture's, or None. The newest, as an older one can be left over."""
    own = [p for p in FOLDER.glob("*.webp") if re.fullmatch(r"[0-9a-f]{16}", p.stem)]
    return max(own, key=lambda p: p.stat().st_mtime_ns, default=None)


def figures():
    own = picture_file()
    cats = [("white", "White cat"), ("black", "Black cat"), ("orange", "Orange cat"), ("grey", "Grey cat")]
    return cats + ([(f"own-{own.stem}", "Your picture")] if own else [])


def buttons():
    return [("choose", "Choose Picture")] + ([("remove", "Remove")] if picture_file() else [])


def clicked(button):
    # the window to pick a file stays open for as long as it takes
    threading.Thread(target=choose if button == "choose" else remove, daemon=True, name="oncord-buddy").start()


SETTINGS = define_settings(
    NAME,
    {
        "figure": {
            "type": "select",
            "label": "Figure",
            "description": "Who follows your mouse",
            "default": "white",
            "options": figures,
        },
        "size": {
            "type": "select",
            "label": "Size",
            "description": "How big it is",
            "default": "normal",
            "options": [("small", "Small"), ("normal", "Normal"), ("large", "Large"), ("huge", "Huge")],
        },
        "speed": {
            "type": "select",
            "label": "Speed",
            "description": "How fast it runs",
            "default": "normal",
            "options": [("slow", "Slow"), ("normal", "Normal"), ("fast", "Fast"), ("faster", "Very fast")],
        },
        "picture": {
            "type": "button",
            "label": "Your own picture",
            "description": "A PNG or GIF of up to 10 MB, and a GIF only moves while it runs",
            "options": buttons,
            "on_click": clicked,
        },
    },
)


def convert(data):
    """A PNG's or GIF's bytes as a square WebP with all its frames."""
    from PIL import Image, ImageSequence

    if len(data) > MOST_BYTES:
        raise Refused(TOO_BIG)
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "GIF")) as im:
            if max(im.size) > MOST_PIXELS:
                raise Refused(TOO_BIG)
            scale = SIDE / max(im.size)
            size = [max(1, round(n * scale)) for n in im.size]
            how = Image.Resampling.NEAREST if max(im.size) <= PIXEL_ART else Image.Resampling.LANCZOS
            frames, times = [], []
            for frame in ImageSequence.Iterator(im):
                if max(frame.size) > MOST_PIXELS:  # a later frame can be bigger than the first
                    raise Refused(TOO_BIG)
                square = Image.new("RGBA", (SIDE, SIDE))
                square.paste(frame.convert("RGBA").resize(size, how), ((SIDE - size[0]) // 2, (SIDE - size[1]) // 2))
                frames.append(square)
                times.append(min(10_000, max(20, int(frame.info.get("duration") or 100))))
                if len(frames) == MOST_FRAMES:
                    break
        out = io.BytesIO()
        more = {"save_all": True, "append_images": frames[1:], "duration": times, "loop": 0} if len(frames) > 1 else {}
        frames[0].save(out, "WEBP", lossless=True, **more)
    except Refused:
        raise
    except Exception as e:  # Pillow raises many kinds for a damaged file
        log.info("CursorBuddy: a picture wasn't read: %s", what(e))
        raise Refused(NOT_ONE) from e
    webp = bytearray(out.getvalue())
    if webp[12:16] == b"VP8X":  # libwebp forgets to say that some GIFs are see-through, and they'd be on black
        webp[20] |= 0x10
    return bytes(webp)


def keep(data):
    """Takes the place of the one before. Its name is new for each picture, because Phoenix keeps what it has loaded."""
    name = hashlib.sha256(data).hexdigest()[:16]
    FOLDER.mkdir(parents=True, exist_ok=True)
    new = FOLDER / f"{name}.webp"
    part = new.with_suffix(".tmp")
    part.write_bytes(data)
    retry(lambda: part.replace(new))
    SETTINGS.store.figure = f"own-{name}"
    for old in FOLDER.glob("*.webp"):
        if old != new:
            with contextlib.suppress(OSError):  # still open in Windows: the next choice takes it away
                retry(old.unlink)


def choose():
    paths = file_picker.pick("Choose a picture", ending=ENDINGS, about="PNG and GIF pictures")
    if not paths:
        if paths is None:
            notify(NO_WINDOW)
        return
    try:
        with open(paths[0], "rb") as f:
            keep(convert(f.read(MOST_BYTES + 1)))
    except Refused as why:
        notify(str(why))
        return
    except OSError as e:
        log.warning("CursorBuddy: a picture wasn't saved: %s", what(e))
        notify("Couldn't save your picture")
        return
    write_state()
    notify("Your picture is ready")


def remove():
    own = picture_file()
    if own:
        retry(lambda: own.unlink(missing_ok=True))
    write_state()  # the figure is the white cat again, as its value doesn't fit any more


def on_cdn(req):
    m = ADDRESS.fullmatch(req.path.split("?")[0])
    if not m:
        return None
    try:
        data = (FOLDER / f"{m[1]}.webp").read_bytes()
    except OSError:
        return http.Response.make(404, b"")
    return http.Response.make(200, data, {"content-type": "image/webp", "cache-control": "public, max-age=86400"})
