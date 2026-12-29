# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading theme files and quickcss.css. They come from strangers, so nothing in one may stop oncord: only a normal file is
opened, only so much of it is read, and the work on it has a time limit. If oncord stops all the same, it starts without
them the next time."""

import os
import re
import stat
import threading
import time

import oncord_native
import own_guard
import paths
import settings_store
from files import write_atomic
from logs import log, what

MOST_BYTES = 1024 * 1024  # of a theme
MOST_OWN = 4 * MOST_BYTES  # of quickcss.css: some have pictures in them
HEADER_BYTES = 40_000
SECONDS = 3.0

MARK = "themes-reading"  # there while a file is being read, with the proxy's pid
OFF = ("no-themes", "no-themes.txt")  # a file or a folder with this name: Discord has its own colours
STOPPED = (
    "oncord stopped while it read your themes, so they are off. Switch one on in Settings, Themes to use them again"
)
SWITCHED_OFF = "Your themes and colours are off. Switch a theme on in Settings, Themes to use them again"


class TooSlow(Exception):
    pass


def read(path, most):
    """Its first bytes, one more than `most` if it's longer. OSError for a pipe or a device, which could wait forever."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise OSError("not a normal file")
    # it can have become a pipe since
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with open(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a normal file")
        return f.read(most + 1)


def split_comments(css):
    """(the css without them, what comes after a "/*" that never ends)"""
    kept, at = [], 0
    while (start := css.find("/*", at)) >= 0:
        kept.append(css[at:start])
        end = css.find("*/", start + 2)
        if end < 0:
            return " ".join(kept), css[start:]
        at = end + 2
    return " ".join([*kept, css[at:]]), ""


# From the start of a word, so that its letters aren't gone through again for each one
_NAME = re.compile(r"(?<![a-z0-9_-])([a-z0-9_-]+)\s*:", re.I)


def declarations(css):
    """The custom properties in order: [(name without --, value)]."""
    out = []
    for piece in re.split("[;{}]", css):
        for m in _NAME.finditer(piece) if "--" in piece else ():
            _before, dashes, name = m[1].partition("--")
            if dashes and name:
                out.append((name.lower(), piece[m.end() :].strip()))
                break
    return out


_reading = threading.RLock()


def in_time(work, *args):
    """work(*args), or TooSlow. Python can only be stopped between two steps, so no single one may take long: the
    patterns that go over a file must be done after one pass."""
    mark = paths.config_dir() / MARK
    with _reading:
        try:
            mark.write_text(f"{os.getpid()}\n", encoding="utf-8")
        except OSError:
            pass
        try:
            for again in (True, True, False):
                began = time.thread_time()
                try:
                    return own_guard.timed(SECONDS, work, *args)
                except own_guard.TooSlow as error:
                    # hardly any work done: the PC was busy or asleep
                    if not again or time.thread_time() - began > SECONDS / 4:
                        raise TooSlow(str(error)) from None
        finally:
            try:
                mark.unlink(missing_ok=True)
            except OSError:
                pass


def paused():
    folder = paths.config_dir()
    return any(os.path.lexists(folder / name) for name in OFF)


def _stopped_last_time():
    mark = paths.config_dir() / MARK
    try:
        pid = int(mark.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        pid = 0
    if pid > 0 and oncord_native._running(pid):  # this proxy, or one that is ending
        return False
    try:
        mark.unlink(missing_ok=True)
        write_atomic(paths.config_dir() / OFF[0], "Delete this file to use your themes and colours in oncord again.\n")
    except OSError as e:
        log.warning("themes: couldn't be switched off: %s", what(e))
        return False
    return True


def at_start():
    """Before anything reads a theme. What to tell the user, or None."""
    if _stopped_last_time():
        log.warning("themes: oncord stopped while it read them, so they are off")
        return STOPPED
    return SWITCHED_OFF if paused() else None


def resume():
    """The user wants colours again. The themes stay off, as the page showed them: one of them can be the reason."""
    if not paused():
        return
    settings_store.edit_settings(lambda data: data.update(themes=[]))
    for name in OFF:
        path = paths.config_dir() / name
        try:
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink(missing_ok=True)
        except OSError as e:
            log.warning("themes: %s is still there: %s", name, what(e))
