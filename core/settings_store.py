# SPDX-License-Identifier: GPL-3.0-or-later
"""settings.json. The settings window, the native page and the user all change it, so call settings() each time
instead of keeping a copy."""

import json
import locale
import os
import shutil
import threading
import time

import paths
from files import retry, write_atomic
from logs import log

CONFIG = paths.config_dir() / "settings.json"


def read_settings(before_mending=None):
    """Raises if the file can't be read or parsed. before_mending(name) is called for a part that has to be dropped."""
    try:
        raw = retry(CONFIG.read_bytes)
    except FileNotFoundError:
        return {"plugins": {}}
    try:
        data = json.loads(raw)
    except UnicodeDecodeError:  # written by an older oncord in Windows' ANSI code page
        data = json.loads(raw.decode(locale.getpreferredencoding(False)))
    if not isinstance(data, dict):
        raise ValueError("it should hold one {...} object")
    for name in ("plugins", "config"):
        if not isinstance(data.get(name, {}), dict):  # changed by hand
            if data[name] and before_mending:
                before_mending(name)
            data[name] = {}
    return data


def load_settings():
    try:
        return read_settings()
    except Exception as e:
        log.error("settings.json is broken (%s), using defaults", e)
        return {"plugins": {}}


_write_lock = threading.Lock()


def _broken():
    return CONFIG.with_name("settings.broken.json")


def _keep_copy(name):
    log.error('settings.json: "%s" should hold {...}: kept as %s, starting that part anew', name, _broken().name)
    retry(lambda: shutil.copy2(CONFIG, _broken()))


def edit_settings(change):
    """change(data) edits the dict in place, under a lock. A broken file is kept as settings.broken.json, also if only
    a part is; one that can't be read at all is left alone (OSError)."""
    with _write_lock:
        try:
            data = read_settings(_keep_copy)
        except ValueError as e:
            log.error("settings.json is broken (%s): kept as %s, starting a new one", e, _broken().name)
            retry(lambda: os.replace(CONFIG, _broken()))
            data = {"plugins": {}}
        change(data)
        write_atomic(CONFIG, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def save_config(plugin, cfg):
    edit_settings(lambda data: data.setdefault("config", {}).update({plugin: cfg}))


def save_keys(plugin, keys):
    """Changes these and leaves the plugin's others as they are in the file."""

    def change(data):
        table = data.setdefault("config", {})
        old = table.get(plugin)
        table[plugin] = {**(old if isinstance(old, dict) else {}), **keys}

    edit_settings(change)


# Two writes in one clock tick (16 ms on Windows) have the same mtime, so a file changed in the last 2 seconds is
# always re-read.
FRESH = 2 * 10**9
_NEVER = object()
_cache = {"stamp": _NEVER, "data": {"plugins": {}}}
_on_change = []
_read_lock = threading.RLock()  # so a slow reader can't put older settings back


def on_change(fn):
    """Calls fn(data) each time settings() finds different settings."""
    _on_change.append(fn)
    return fn


def settings():
    """The same dict until they change."""
    with _read_lock:
        try:
            st = CONFIG.stat()
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        fresh = stamp is not None and abs(time.time_ns() - stamp[0]) < FRESH
        if stamp != _cache["stamp"] or fresh:
            first = _cache["stamp"] is _NEVER
            _cache["stamp"] = stamp
            data = load_settings()
            if first or data != _cache["data"]:
                _cache["data"] = data
                for fn in _on_change:
                    fn(data)
        return _cache["data"]


def settings_mtime():
    try:
        return CONFIG.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def debug():
    """Logs every request and gateway event name."""
    return bool(settings().get("debug"))
