# SPDX-License-Identifier: GPL-3.0-or-later
"""Exports the settings to one file and imports it again. Secrets and account data are never exported."""

import copy
import datetime
import json
import math
import os
import re
import threading
from pathlib import Path

import downloads
import file_picker
import notices
import oncord_native
import own_plugins
import paths
import plugin_info
import plugin_loader
import settings_store
import themes
import updater
from discord_data import CDN
from files import retry
from logs import DISCORD_TOKEN, log, what
from texts import one_line, unmarked

FORMAT = 1  # raise it when an older oncord couldn't load the file, also for a new key in SHAPES
MAX_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 40
KEYS = {"oncord_backup", "version", "settings", "quickcss", "themes"}


class BadBackup(ValueError):
    """The message is shown to the user."""


# (plugin, setting) -> what it is
LEFT_OUT = {
    ("GifProviderSwitcher", "giphyKey"): "Giphy API key",
    ("MusicRichPresence", "apiKey"): "Last.fm API key",
    ("MusicRichPresence", "told"): "Music apps you were told about",
    ("BetterSessions", "known"): "IDs of your logins",
    ("BetterSessions", "devices"): "Your logins and where they are",
    ("BetterSessions", "names"): "Names you gave your logins",
    ("IgnoreActivities", "seen"): "Games and apps you used lately",
    ("AutoDndWhilePlaying", "seen"): "Games and apps you used lately",
    ("RelationshipNotifier", "known"): "Saved list of your friends and servers",
}
LEFT_OUT_TEXT = (
    "Leaves out API keys and other secrets you gave to plugins, your list of logins, "
    "the games you played lately, your saved list of friends and servers, your streaks and the pictures you chose. "
    "The names and IDs of people you picked in plugins are in it, so think about who you give it to."
)
# A file from somebody else could do harm with these, so a restore leaves them as they are on this PC.
STAYS = {  # -> what it is without a value
    "auto_update": True,
    "test_versions": False,
    "debug": False,
    "phoenix_access": True,
    "fast_pictures": True,
}
STAYS_IN_PLUGINS = {
    ("AlwaysTrust", "domain"),  # these two take Discord's warnings away
    ("AlwaysTrust", "file"),
    ("MusicRichPresence", "instanceBaseURL"),  # an address oncord asks, or sends to
    ("MusicRichPresence", "instanceAPIBaseUrl"),
    ("ReplaceGoogleSearch", "customEngineName"),
    ("ReplaceGoogleSearch", "customEngineURL"),
    ("XSOverlay", "webSocketPort"),  # which program gets your messages
    ("XSOverlay", "soundPath"),  # on Windows a path can lead to another computer
    ("MusicRichPresence", "lookUpCovers"),  # these send more to others
    ("ReviewDB", "countInProfiles"),
    ("Translate", "autoTranslate"),
    ("ViewRaw", "stripSensitiveData"),  # keeps your email address out of what you copy
    ("StreamerModeOnStream", "ours"),  # what it did on this PC
}
# They send something to services besides Discord, as site/privacy lists them. Those that do it by themselves are first.
USES_OTHERS = (
    *("Decor", "Dearrow", "USRBG", "ReviewDB", "MusicRichPresence", "SpotifyControls", "GifProviderSwitcher"),
    *("Translate", "SpotifyShareCommands", "EditUsers", "ReverseImageSearch", "ReplaceGoogleSearch", "petpet"),
)
# The question names the plugin if one of these is new: they change what you send, or who somebody seems to be.
NAMED = {
    ("CustomCommands", "messages"),
    ("CustomCommands", "tagsList"),
    ("CustomRPC", "profiles"),
    ("EditUsers", "names"),
    ("EditUsers", "users"),
    ("TextReplace", "replacements"),
}
# secrets of any other plugin
_SECRET_NAME = re.compile(
    r"token|secret|passw(or)?d|webhook|api[_-]?key|(?<!hot)(?<!shortcut)key$|credential|cookie"
    r"|bearer|auth(?!or)|session|login",
    re.I,
)
_SECRET_VALUE = re.compile(
    r"/api/(v\d+/)?webhooks/\d+/"  # whoever has the address can post
    rf"|{DISCORD_TOKEN}"
    r"|://[^/\s:@]+:[^/\s@]+@"  # an address with a password
    r"|[?&](access_token|token|api_?key|key|secret)=[^&\s]",
    re.I,
)


def _looks_secret(name, value):
    todo = [(name, value, 0)]
    while todo:
        name, value, depth = todo.pop()
        if depth > MAX_DEPTH:
            raise BadBackup("A plugin's settings are nested too deeply.")
        if isinstance(value, dict):
            todo += [(str(k), v, depth + 1) for k, v in value.items()]
        elif isinstance(value, list):
            todo += [(name, v, depth + 1) for v in value]
        elif isinstance(value, str) and value and (_SECRET_NAME.search(name) or _SECRET_VALUE.search(value)):
            return True
    return False


def _split(settings):
    """(settings without the secrets, {(plugin, setting): secret})."""
    config = settings.get("config")
    if not isinstance(config, dict):
        return dict(settings), {}
    shared, secrets = {}, {}
    for plugin, values in config.items():
        if not isinstance(values, dict):
            continue
        shared[plugin] = {}
        for key, value in values.items():
            if (plugin, key) in LEFT_OUT or _looks_secret(key, value):
                secrets[plugin, key] = value
            else:
                shared[plugin][key] = value
    return dict(settings, config=shared), secrets


def _is_bool(value):
    return isinstance(value, bool)


def _is_table(value, fits):
    return isinstance(value, dict) and len(value) <= 2000 and all(len(k) <= 100 and fits(v) for k, v in value.items())


SHAPES = {
    "plugins": lambda v: _is_table(v, _is_bool),
    "config": lambda v: _is_table(v, lambda values: isinstance(values, dict)),
    "ui": lambda v: _is_table(v, lambda x: isinstance(x, (bool, int, float, str))),
    "themes": lambda v: isinstance(v, list) and len(v) <= 1000 and all(themes.safe_name(n) for n in v),
    "auto_update": _is_bool,
    "test_versions": _is_bool,
    "debug": _is_bool,
    "load_notification": _is_bool,
    "phoenix_access": _is_bool,
    "fast_pictures": _is_bool,
}


def _text(path):
    """Bytes that aren't UTF-8 survive the way there and back."""
    return retry(path.read_bytes).decode("utf-8", errors="surrogateescape")


def _css():
    return paths.config_dir() / "quickcss.css"


def _snapshot(settings, everything=False):
    """everything: include theme files over themes.MAX_BYTES."""
    settings = {key: settings[key] for key, fits in SHAPES.items() if key in settings and fits(settings[key])}
    folder = themes.folder()
    data = {
        "oncord_backup": FORMAT,
        "version": updater.current_version(),
        "settings": _split(settings)[0],
        "quickcss": _text(_css()) if _css().is_file() else None,
        "themes": {
            name: _text(folder / name)
            for name in themes.files()
            if everything or (folder / name).stat().st_size <= themes.MAX_BYTES
        },
    }
    return json.dumps(data, indent=2) + "\n"


def _write_new(folder, stem, text):
    """Never overwrites: "stem (2).json" and so on."""
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(1, 10000):
        path = folder / (f"{stem}.json" if number == 1 else f"{stem} ({number}).json")
        try:
            f = open(path, "x", encoding="utf-8", newline="\n")
        except FileExistsError:
            continue
        try:
            with f:
                f.write(text)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path
    raise OSError("too many backups in that folder")


def _today():
    return datetime.date.today().isoformat()


def export_settings():
    try:
        text = _snapshot(settings_store.read_settings())
    except ValueError as e:
        raise OSError(f"settings.json can't be saved: {e}") from e
    if len(text) > MAX_BYTES:
        raise OSError("the themes are too big for one backup")
    return _write_new(downloads.folder(), f"oncord-backup-{_today()}", text)


def pick_file():
    """Blocks: call it on its own thread."""
    files = file_picker.pick("Choose an oncord backup", ending=".json", about="oncord backup", start=downloads.folder())
    return files[0] if files else None


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def _whole(text):
    if len(text) > 30:
        raise ValueError(text)
    return int(text)


def _load(path):
    """Read and validate a backup: (settings, {path: bytes to write}). Raises BadBackup."""
    path = Path(path)
    not_one = "That file isn't an oncord backup."
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except (OSError, ValueError) as e:
        raise BadBackup("That file couldn't be opened.") from e
    if len(raw) > MAX_BYTES:
        raise BadBackup("That file is too big to be an oncord backup.")
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_float=_number, parse_int=_whole, parse_constant=_number)
    except (ValueError, RecursionError) as e:
        raise BadBackup(not_one) from e
    version = data.get("oncord_backup") if isinstance(data, dict) else None
    if type(version) is not int or version < 1:
        raise BadBackup(not_one)
    if version > FORMAT:
        raise BadBackup("That backup is from a newer oncord. Update oncord first.")

    damaged = "That backup is damaged or was changed."
    settings, css, sheets = data.get("settings"), data.get("quickcss"), data.get("themes")
    if (
        set(data) != KEYS
        or not isinstance(data["version"], str)
        or not isinstance(settings, dict)
        or not (css is None or isinstance(css, str))
        or not isinstance(sheets, dict)
    ):
        raise BadBackup(damaged)
    if not all(key in SHAPES and SHAPES[key](value) for key, value in settings.items()):
        raise BadBackup(damaged)
    if len({name.casefold() for name in sheets}) != len(sheets) or not all(
        themes.safe_name(name) and isinstance(text, str) for name, text in sheets.items()
    ):
        raise BadBackup(damaged)
    texts = {themes.folder() / name: text for name, text in sheets.items()}
    if css is not None:
        texts[_css()] = css
    try:
        settings = _split(settings)[0]
        json.dumps(settings, ensure_ascii=False).encode("utf-8")  # must be writable to settings.json
        return settings, {p: text.encode("utf-8", errors="surrogateescape") for p, text in texts.items()}
    except (ValueError, RecursionError) as e:
        raise BadBackup(damaged) from e


def _table(settings, key):
    found = settings.get(key)
    return found if isinstance(found, dict) else {}


def _default(name, key):
    settings = getattr(plugin_loader.find(name), "SETTINGS", None)
    return settings.defs.get(key, {}).get("default") if settings else None


def _drop_pictures(theirs, mine):
    """EditUsers loads these by itself: a link tells its owner your IP address, and on Windows a path can lead to
    another computer. True if there were some that aren't on this PC already."""
    dropped = False
    for uid, look in theirs.items():
        for key in ("avatarUrl", "bannerUrl"):
            link = look.get(key) if isinstance(look, dict) else None
            if link and link != _table(mine, uid).get(key) and not str(link).startswith(CDN + "/"):
                del look[key]
                dropped = True
    return dropped


def _made_safe(data, new):
    """(new without what a stranger's file must not change here, labels of the risky plugins it wanted on, labels of
    what it wanted to change besides)."""
    new = dict(new)
    risky, kept = [], []
    for key, default in STAYS.items():
        if new.pop(key, data.get(key, default)) != data.get(key, default):
            kept.append("oncord's own options")
        if key in data:
            new[key] = data[key]

    here, wanted = _table(data, "plugins"), _table(new, "plugins")
    agreed = plugin_info.agreed(data)
    plugins = {name: on for name, on in here.items() if not plugin_loader.find(name)}  # not from this oncord
    for name, on in wanted.items():
        if plugin_loader.find(name):
            plugins[name] = on
    for p in plugin_loader.PLUGINS:
        usual = getattr(p, "ENABLED_BY_DEFAULT", False)
        if plugin_info.risk(p) and plugins.get(p.NAME, usual):
            if not (here.get(p.NAME, usual) and (usual or p.NAME in agreed)):
                plugins[p.NAME] = False
                risky.append(plugin_info.label(p))
    new["plugins"] = plugins

    config = copy.deepcopy(_table(new, "config"))
    here = {name: values for name, values in _table(data, "config").items() if isinstance(values, dict)}
    for name, key in STAYS_IN_PLUGINS:
        now = here.get(name, {}).get(key, _default(name, key))
        if key in config.get(name, {}) and config[name].pop(key) != now:
            kept.append(plugin_loader.label(name))
        if key in here.get(name, {}):
            config.setdefault(name, {})[key] = here[name][key]
    if _drop_pictures(_table(config.get("EditUsers", {}), "users"), _table(here.get("EditUsers", {}), "users")):
        kept.append(plugin_loader.label("EditUsers"))
    for name, values in here.items():
        if own_plugins.entry(name):  # nobody knows what theirs could do
            config[name] = values
    if config or "config" in new:
        new["config"] = config
    return new, sorted(risky), sorted(set(kept))


def _merge(data, new):
    """Put new's settings into data; data's secrets and unknown keys stay. Returns the two lists of _made_safe()."""
    secrets = _split(data)[1]
    new, risky, kept = _made_safe(data, new)
    for key in SHAPES:
        data.pop(key, None)
    data.update(new)
    for (plugin, key), value in secrets.items():
        data.setdefault("config", {}).setdefault(plugin, {})[key] = value
    return risky, kept


def _replace(settings, contents):
    """Returns what _merge() does. On an error, everything is rolled back and it raises."""
    before = {path: retry(path.read_bytes) if path.is_file() else None for path in contents}
    staged, swapped, told = {}, [], []
    try:
        for path, content in contents.items():
            staged[path] = path.with_name(f"{path.name}.{os.getpid()}-import.tmp")
            staged[path].write_bytes(content)
        for path, tmp in staged.items():
            retry(lambda tmp=tmp, path=path: os.replace(tmp, path))
            swapped.append(path)
        settings_store.edit_settings(lambda data: told.extend(_merge(data, settings)))
    except BaseException:
        for path in swapped:
            try:
                if before[path] is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(before[path])
            except OSError as e:
                log.error("import: couldn't put %s back: %s", path.name, e)
        raise
    finally:
        for tmp in staged.values():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return told


_importing = threading.Lock()


def read(path):
    """(what import_settings() takes or None, the question for the user or what's wrong with the file)."""
    try:
        settings, contents = _load(path)
    except BadBackup as e:
        return None, str(e)
    except OSError:
        return None, "The themes folder couldn't be opened. Nothing was changed."
    name = " ".join(unmarked(one_line(Path(path).name)).split())
    name = name if len(name) <= 32 else name[:31] + "\u2026"
    return (settings, contents), _question(name, settings)


def _changes(settings):
    """([plugins it would switch on that use other services], [the others it would], [plugins whose privacy settings
    change or that go off], [NAMED ones]), as labels."""
    now = settings_store.settings()
    new = _made_safe(now, settings)[0]
    here, there = _split(now)[0], _split(new)[0]
    services, others, private, named = [], [], [], []
    for p in plugin_loader.PLUGINS:
        name, label, usual = p.NAME, plugin_info.label(p), getattr(p, "ENABLED_BY_DEFAULT", False)
        was, will = (bool(_table(s, "plugins").get(name, usual)) for s in (here, there))
        if will and not was:
            (services if name in USES_OTHERS else others).append((name, label))
        old, values = (_table(_table(s, "config"), name) for s in (here, there))
        changed = {key for key in old.keys() | values.keys() if _value(old, name, key) != _value(values, name, key)}
        if was and plugin_info.category(p) == "Privacy" and (changed or not will):
            private.append(label)
        elif any((name, key) in NAMED and values.get(key) for key in changed):
            named.append(label)
    services.sort(key=lambda found: USES_OTHERS.index(found[0]))
    strange = [n for n, v in _table(there, "config").items() if v and not plugin_loader.find(n)]
    if set(strange) - _table(here, "config").keys():
        named.append("plugins that aren't oncord's")
    return [label for _, label in services], [label for _, label in others], private, named


def _value(values, name, key):
    return values.get(key, _default(name, key))


def _told(changes, most):
    services, others, private, named = changes
    text = ""
    if services:
        text = f"It switches on {notices.listed(services, most[0])}, using other services"
        text += f", and {len(others)} more. " if others else ". "
    elif others:
        text = f"It switches on {notices.listed(others, most[0])}. "
    if private:
        text += f"It changes your privacy in {notices.listed(private, most[1])}. "
    if named:
        text += f"It changes {notices.listed(named, most[2])}. "
    return text


def _question(name, settings):
    """In a banner's length: the least important names go first, but each part stays, so a file can't crowd one out."""
    changes = _changes(settings)
    for most in ((4, 3, 4), (4, 3, 2), (4, 2, 1), (3, 1, 1), (2, 1, 1), (1, 1, 1)):
        text = (
            f"Replace your settings with {name}? Only do it if you trust who made it. "
            f"{_told(changes, most)}Click Restore a Backup again for yes."
        )
        if len(text) <= oncord_native.NOTICE_CHARS:
            break
    return text


def import_settings(found):
    """found: from read(). (worked, message for the user). The current settings are saved beside settings.json
    first."""
    settings, contents = found
    with _importing:
        try:
            try:
                now = settings_store.read_settings()
            except ValueError:
                now = {}
            kept = _write_new(
                settings_store.CONFIG.parent, f"before-import-{_today()}", _snapshot(now, everything=True)
            )
        except (OSError, ValueError) as e:
            log.warning("import: couldn't save the current settings: %s", e)
            return False, "Your current settings couldn't be saved first. Nothing was changed."
        try:
            risky, stayed = _replace(settings, contents)
        except Exception as e:
            log.warning("import: %s", what(e))
            return False, "The settings couldn't be written. Your old ones are still there."
    log.info("settings imported; the old ones are in %s", kept.name)
    text = "Restored. Restart Discord to apply everything."
    if risky:
        them = "it's risky. Switch it" if len(risky) == 1 else "they're risky. Switch them"
        text += f" Still off: {notices.listed(risky, 5)}, as {them} on in Plugins if you want."
    if stayed:
        text += f" Some settings stayed as they were here: {notices.listed(stayed, 4)}."
    return True, text
