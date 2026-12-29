# SPDX-License-Identifier: GPL-3.0-or-later
"""Themes: .css files in the themes folder. Only colour variables count; the theme switched on last wins, and QuickCSS
goes on top. Nothing is ever downloaded: @import and image addresses are ignored."""

import os
import re
import threading
import time

import theme_files
import window_parts

import oncord_api
import paths
import plugin_loader
import settings_store
from logs import log, what
from texts import one_line, unmarked

LAYER = "Themes"  # sorts after "ClientTheme", so themes win
MAX_BYTES = theme_files.MOST_BYTES
MAX_SHOWN = 60
TITLE_CHARS, DESCRIPTION_CHARS = 60, 200
NO_COLOURS = "Uses no colours Discord knows"
TOO_BIG = "Too big to use (over 1 MB)"
TOO_SLOW = "Takes too long to read, so it isn't used"
UNREADABLE = "Couldn't be read"


def folder():
    path = paths.config_dir() / "themes"
    path.mkdir(parents=True, exist_ok=True)
    return path


_DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)\.", re.I)  # reserved names on Windows


def safe_name(name):
    """Valid on every system, and never a path."""
    if not isinstance(name, str) or not name.lower().endswith(".css") or name.startswith(".") or name != name.strip():
        return False
    if re.search(r'[\x00-\x1f\x7f\\/:*?"<>|]', name) or _DEVICE.match(name):
        return False
    try:
        return len(name.encode("utf-8")) <= 200
    except UnicodeEncodeError:
        return False


def files():
    try:
        found = [p.name for p in folder().iterdir() if safe_name(p.name) and p.is_file()]
    except OSError:
        return []
    return sorted(found, key=lambda name: (name.casefold(), name))


def _switched_on(settings):
    names = settings.get("themes")
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def enabled():
    """Oldest first."""
    return [] if theme_files.paused() else _switched_on(settings_store.settings())


def _colours(css):
    quick_css = plugin_loader.find("QuickCSS")
    if quick_css is None:
        return {}
    return quick_css.compile_css(theme_files.split_comments(css)[0])["colors"]


# a tag starts a line, or is one of the known ones anywhere (some themes put all on one line)
_TAG = re.compile(r"(?:^[ \t]*@(\w+)|\s@(name|description|author|version|source|website|license)\b)", re.M)


def _header(css):
    """{"name": ..., "author": ...} from the comment at the top."""
    css = css.lstrip("\ufeff \t\r\n")
    end = css.find("*/")
    if not css.startswith("/**") or end < 3:
        return {}
    body = re.sub(r"^[ \t]*\*+", "", css[3 : min(end, 10000)], flags=re.M)
    parts = _TAG.split(body)
    tags = {}
    for own_line, known, text in zip(parts[1::3], parts[2::3], parts[3::3], strict=False):
        tags.setdefault((own_line or known).lower(), text)
    return tags


def _clean(text, most):
    """One line, without control characters, cut to `most`."""
    text = " ".join(unmarked(one_line(text)).split())
    return text if len(text) <= most else text[: most - 1].rstrip() + "\u2026"


def _short_name(name):
    return _clean(re.sub(r"(\.theme)?\.css$", "", name, flags=re.I), TITLE_CHARS) or "Theme"


def _about(name, css):
    """(title, description) from the header."""
    tags = _header(css)
    title = _clean(tags.get("name", ""), TITLE_CHARS) or _short_name(name)
    description, author = (_clean(tags.get(tag, ""), DESCRIPTION_CHARS) for tag in ("description", "author"))
    if author:
        description = f"{description.rstrip('.')}, by {author}" if description else f"By {author}"
    return title, _clean(description, DESCRIPTION_CHARS)


def _stamp_of(name):
    st = (folder() / name).stat()
    # just saved: a second save could have the same timestamp
    fresh = abs(time.time_ns() - st.st_mtime_ns) < settings_store.FRESH
    return (st.st_mtime_ns, st.st_size, st.st_ino), fresh


def _cached(kept, name, make):
    """make(name)'s answer until the file changes, also that it can't be used."""
    try:
        stamp, fresh = _stamp_of(name)
        known = kept.get(name)
        if known and known[0] == stamp and (not fresh or known[2]):
            return known[1]
    except OSError:
        return UNREADABLE, None
    failed = True
    try:
        result = make(name, stamp[1])
        failed = False
    except theme_files.TooSlow:
        result = TOO_SLOW, None
    except OSError:  # open in another program, maybe only for a moment
        kept.pop(name, None)
        return UNREADABLE, None
    except Exception as e:
        log.warning("theme %s: %s", name, what(e))
        result = UNREADABLE, None
    kept[name] = (stamp, result, failed)
    return result


_headers, _read = {}, {}  # file name -> (stamp, (what is wrong with it or "", what was read), did it fail)


def _read_header(name, size):
    css = theme_files.read(folder() / name, theme_files.HEADER_BYTES).decode("utf-8", errors="replace")
    return TOO_BIG if size > MAX_BYTES else "", _about(name, css)


def _read_colours(name, _size):
    raw = theme_files.read(folder() / name, MAX_BYTES)
    if len(raw) > MAX_BYTES:
        return TOO_BIG, {}
    colours = theme_files.in_time(_colours, raw.decode("utf-8", errors="replace"))
    return "" if colours else NO_COLOURS, colours


def _colours_of(name):
    """(what is wrong or "", colours) of a theme that is on."""
    wrong, colours = _cached(_read, name, _read_colours)
    return wrong, colours or {}


def _row(name, on):
    """(title, description). Of a theme that is off only the header is read, and nothing here reads more: Discord's start
    waits for the page's files."""
    wrong, about = _cached(_headers, name, _read_header)
    title, description = about or (_short_name(name), "")
    if on and not wrong and name in _read:
        wrong = _read[name][1][0]
    return title, wrong or description


def listing():
    """[(file name, title, description, on)], at most MAX_SHOWN; those that are on always fit."""
    on = set(enabled())
    names = files()
    shown = set(sorted(names, key=lambda name: name not in on)[:MAX_SHOWN])
    return [(name, *_row(name, name in on), name in on) for name in names if name in shown]


def set_on(filename, on):
    """False if there is no such file."""
    there = files()
    # the page's files collapse spaces, so a name with two in a row comes back with one
    name = filename if filename in there else next((n for n in there if " ".join(n.split()) == filename), None)
    if name is None:
        return False

    def change(data):
        names = _switched_on(data)
        if on and name not in names:
            names.append(name)
        elif not on:
            names = [n for n in names if n != name]
        data["themes"] = names

    if on:
        theme_files.resume()
    settings_store.edit_settings(change)
    if on:
        _colours_of(name)  # so the page says at once if something is wrong with it
    return True


def colours():
    """Every theme that is on, the last one on top."""
    out = {}
    names = enabled()
    there = files() if names else ()
    for name in names:
        if name in there:
            window_parts.put_over(out, _colours_of(name)[1])
    return out


def _stamp():
    """Changes when a theme is added, saved, renamed, deleted or switched."""
    out = [("", *enabled())]
    for name in files():
        try:
            st = os.stat(folder() / name)
            out.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return out


_seen = {"stamp": None}


def check(changed):
    """Calls changed() if the folder changed since the last call."""
    stamp = _stamp()
    if stamp != _seen["stamp"]:
        _seen["stamp"] = stamp
        there = {entry[0] for entry in stamp}
        for kept in (_headers, _read):
            for name in set(kept) - there:
                kept.pop(name, None)
        colours()
        changed()


def _watch(changed, interval):
    while True:
        time.sleep(interval)
        try:
            check(changed)
        except Exception as e:
            log.warning("themes: %s", what(e))


def start(changed=None, interval=1.0):
    """changed() by default rewrites the native page's files."""
    if changed is None:
        import oncord_native

        changed = oncord_native.write_state
    oncord_api.palette_layers[LAYER] = colours
    threading.Thread(target=_watch, args=(changed, interval), daemon=True, name="oncord-themes").start()
