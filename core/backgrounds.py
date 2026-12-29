# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's own pictures behind Discord or one part of it, from the Themes page. They are scaled down once and kept
in oncord's data folder. Phoenix gets them from oncord by their address, and they never reach Discord. quick_css's
native.picture.c paints them."""

import hashlib
import io
import re
import threading

import colours
from mitmproxy import http

import file_picker
import oncord_native
from files import retry
from logs import log, what
from oncord_api import data_dir, notify

# in QuickCSS's settings: {"window": {"file": ..., "size": [w, h], "strength": 30}}. A key of colours.ONLY in the place of
# "window" is that part's own picture, or without a file how much of the window's shows there
KEY = "pictures"
WINDOW = "window"
ADDRESS = re.compile(r"/oncord/background/([0-9a-f]{16})\.webp")
NAME = re.compile(r"[0-9a-f]{16}")

ENDINGS = (".png", ".jpg", ".jpeg", ".webp")
MOST_BYTES = 30 * 1024 * 1024
MOST_PIXELS = 12000  # on each side
MOST_IN_ALL = 60_000_000  # they are all in memory while it's read
FITS = (2560, 1600)  # px kept: covers a window of this size
MOST_KEPT = 5000  # on each side, of a very long or wide one
lock = threading.RLock()  # around reading, changing and saving: two windows to pick a file can close at once

STRENGTHS = (0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100)
USUAL = 25

TOO_BIG = "That picture is too big. It can have up to 30 MB and 60 megapixels"
NOT_ONE = "oncord can't read that file. Choose a PNG, JPG or WebP picture"
NO_WINDOW = "Couldn't open a window to pick a file. On Linux it needs a desktop portal, zenity or kdialog"


class Refused(Exception):
    """Its text is for the user."""


def folder():
    return data_dir() / "backgrounds"


def convert(data):
    """(WebP, (width, height)) of a picture file's bytes, without what a camera wrote into it."""
    from PIL import Image, ImageOps

    if len(data) > MOST_BYTES:
        raise Refused(TOO_BIG)
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as im:
            if max(im.size) > MOST_PIXELS or im.width * im.height > MOST_IN_ALL:
                raise Refused(TOO_BIG)
            im.draft("RGB", [n * 2 for n in FITS])  # a JPEG is read smaller right away
            clear = im.has_transparency_data
            out = ImageOps.exif_transpose(im)
            if out.mode.startswith("I"):  # 16-bit grey: Pillow would cut it off at 255
                out = out.convert("I").point(lambda n: n / 257).convert("L")
            out = out.convert("RGBA" if clear else "RGB")
        scale = min(1, max(FITS[0] / out.width, FITS[1] / out.height), MOST_KEPT / max(out.size))
        size = tuple(max(1, round(n * scale)) for n in out.size)
        if size != out.size:
            out = out.resize(size, Image.Resampling.LANCZOS)
        file = io.BytesIO()
        out.save(file, "WEBP", quality=88, method=4)
    except Refused:
        raise
    except Exception as e:  # Pillow raises many kinds for a damaged file
        log.info("backgrounds: a picture wasn't read: %s", what(e))
        raise Refused(NOT_ONE) from e
    return file.getvalue(), size


def steps(where):
    return STRENGTHS[1:] if where == WINDOW else STRENGTHS


def _read(where, saved):
    """A picture's settings if they are whole and its file is there, else None."""
    try:
        strength = saved["strength"]
        if type(strength) is not int or strength not in steps(where):
            return None
        if "file" not in saved:
            return None if where == WINDOW else {"strength": strength}
        file, (w, h) = saved["file"], saved["size"]
        if NAME.fullmatch(file) and all(type(n) is int and 0 < n <= MOST_KEPT for n in (w, h)):
            if (folder() / f"{file}.webp").is_file():
                return {"file": file, "size": [w, h], "strength": strength}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def pictures():
    """{where: its settings}"""
    saved = colours.saved(KEY)
    if not isinstance(saved, dict):
        return {}
    return {where: p for where in (WINDOW, *colours.ONLY) if (p := _read(where, saved.get(where)))}


def lines():
    """native-palette.txt's lines."""
    out = []
    for where, p in pictures().items():
        size = "{} {}".format(*p["size"]) if "file" in p else "0 0"
        for region in (WINDOW,) if where == WINDOW else colours.ONLY[where][3]:
            out.append(f"%{region.removeprefix('&')}\t{p.get('file', '-')} {size} {p['strength']}\n")
    return "".join(out)


def _save(now):
    colours.save(now, KEY)
    used = {p.get("file") for p in now.values()}
    for old in folder().glob("*.webp"):
        if old.stem not in used:
            retry(lambda old=old: old.unlink(missing_ok=True))


def keep(where, data, size):
    with lock:
        # its name is new for each picture, because Phoenix keeps what it has loaded
        name = hashlib.sha256(data).hexdigest()[:16]
        folder().mkdir(parents=True, exist_ok=True)
        new = folder() / f"{name}.webp"
        part = new.with_suffix(".tmp")
        part.write_bytes(data)
        retry(lambda: part.replace(new))
        now = pictures()
        strength = now[where]["strength"] if "file" in now.get(where, ()) else USUAL
        _save(now | {where: {"file": name, "size": list(size), "strength": strength}})


def choose(where):
    """Blocks until the window to pick a file closes."""
    paths = file_picker.pick("Choose a picture", ending=ENDINGS, about="Pictures")
    if not paths:
        if paths is None:
            notify(NO_WINDOW)
        return
    try:
        with open(paths[0], "rb") as f:
            keep(where, *convert(f.read(MOST_BYTES + 1)))
    except Refused as why:
        notify(str(why))
        return
    except OSError as e:
        log.warning("backgrounds: a picture wasn't saved: %s", what(e))
        notify("Couldn't save your picture")
        return
    colours.switch_on()
    oncord_native.write_state()


def remove(where):
    with lock:
        now = pictures()
        now.pop(where, None)
        _save(now)


def change(where, what_, value):
    """A click on the Themes page. what_: "picture" or "strength"."""
    with lock:
        now = pictures()
        if what_ == "picture" and value == "choose":
            threading.Thread(target=choose, args=(where,), daemon=True, name="oncord-background").start()
        elif what_ == "picture" and value == "remove":
            remove(where)
        elif what_ == "strength" and value in map(str, steps(where)) and (where in now or WINDOW in now):
            _save(now | {where: now.get(where, {}) | {"strength": int(value)}})
        else:
            raise ValueError("no such picture")


def rows(part, on, where=WINDOW, before=""):
    """For the page (core/colours.py). on: is QuickCSS on? before: what its keys start with"""
    now = pictures()
    own, behind = now.get(where, {}), now.get(WINDOW)
    buttons = [("choose", "Change Picture"), ("remove", "Remove")] if "file" in own else [("choose", "Choose Picture")]
    out = [(part, before + "picture", "select", "", "Picture", "", buttons)]
    if on and ("file" in own or behind):
        choices = [(str(n), f"{n} %") for n in steps(where)]
        name = "Strength" if "file" in own or where == WINDOW else "See-through"
        out.append((part, before + "strength", "select", str((own or behind)["strength"]), name, "", choices))
    return out


def answer(req):
    """For Phoenix's request for one of the pictures, else None."""
    m = ADDRESS.fullmatch(req.path.split("?")[0])
    if not m:
        return None
    try:
        data = (folder() / f"{m[1]}.webp").read_bytes()
    except OSError:
        return http.Response.make(404, b"")
    return http.Response.make(200, data, {"content-type": "image/webp", "cache-control": "public, max-age=86400"})
