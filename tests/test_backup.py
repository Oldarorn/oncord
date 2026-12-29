# SPDX-License-Identifier: GPL-3.0-or-later
"""Saving the settings to a file and loading them back."""

import ast
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import remove, temp_home, temp_xdg

HOME = temp_home()
os.environ["USERPROFILE"] = str(HOME)
temp_xdg("CONFIG")
os.environ["ONCORD_DATA_DIR"] = str(temp_xdg("DATA"))
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
import backup
import downloads
import oncord  # noqa: F401
import paths
import plugin_info
import plugin_loader
import settings_store
import themes
import updater

backup._today = lambda: "2026-01-02"
CSS = paths.config_dir() / "quickcss.css"
HOOK = "https://discord.com/api/webhooks/123/abc"
MINE = {
    "plugins": {"QuickCSS": True, "MyOwn": False},
    "config": {
        "GifProviderSwitcher": {"provider": "giphy", "tenorKey": "T-KEY", "giphyKey": "G-KEY"},
        "MusicRichPresence": {"apiKey": "L-KEY", "username": "sam"},
        "BetterSessions": {"known": ["HASH1"], "names": {"HASH1": "laptop"}, "checkInterval": 5},
        "RelationshipNotifier": {"known": {"42": "FRIEND"}, "groups": True},
        "IgnoreActivities": {"seen": ["PLAYED1"]},
        "AutoDndWhilePlaying": {"seen": ["PLAYED2"], "games": "Celeste"},
        "SilenceUsers": {"people": {"300000000000000001": "lou"}},
        "MyOwn": {"where": [{"to": HOOK}], "bot_token": "B-KEY", "size": 3},
    },
    "ui": {"animated_logo": False},
    "themes": ["a.css"],
    "auto_update": False,
    "odd_key": 1,
}
SECRETS = ("T-KEY", "G-KEY", "L-KEY", "HASH1", "laptop", "FRIEND", "webhooks", "B-KEY", "PLAYED1", "PLAYED2")


def fresh():
    assert HOME in downloads.folder().parents or downloads.folder() == HOME
    for path in themes.folder().iterdir():
        remove(path)
    for path in list(paths.config_dir().glob("*.json")) + list(HOME.rglob("*.json")):
        remove(path)
    settings_store.CONFIG.write_text(json.dumps(MINE), encoding="utf-8")
    CSS.write_bytes(b":root { --text-normal: #fff; }\r\n/* \xe9 */")
    (themes.folder() / "a.css").write_text("--text-normal: red;", encoding="utf-8")


def everything():
    """Without native-*: plugins loaded here may write those at any moment."""
    files = [p for p in paths.config_dir().rglob("*") if not p.name.startswith("native-")]
    return {str(p): p.read_bytes() for p in files if p.is_file()}


def assert_same(before, about=""):
    now = everything()
    changed = sorted(Path(p).name for p in before.keys() | now.keys() if before.get(p) != now.get(p))
    assert not changed, (changed, about)


def load(path):
    found, text = backup.read(path)
    return backup.import_settings(found) if found else (False, text)


def bring(data):
    path = Path(tempfile.mkdtemp()) / "b.json"
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    return load(path)


def test_export():
    fresh()
    first = backup.export_settings()
    assert first == HOME / "oncord-backup-2026-01-02.json"  # no Downloads: home
    (HOME / "Downloads").mkdir(exist_ok=True)
    first = backup.export_settings()
    assert first == HOME / "Downloads" / "oncord-backup-2026-01-02.json"
    kept = first.read_bytes()
    assert backup.export_settings().name == "oncord-backup-2026-01-02 (2).json" and first.read_bytes() == kept
    data = json.loads(kept)
    assert set(data) == backup.KEYS and data["oncord_backup"] == 1 and data["version"] == updater.current_version()
    assert not [s for s in SECRETS if s.encode() in kept]
    assert data["settings"]["config"]["GifProviderSwitcher"] == {"provider": "giphy"}
    assert data["settings"]["config"]["AutoDndWhilePlaying"] == {"games": "Celeste"}
    assert data["settings"]["config"]["SilenceUsers"] == {"people": {"300000000000000001": "lou"}}
    assert "names and IDs of people" in backup.LEFT_OUT_TEXT
    assert data["settings"]["config"]["MyOwn"] == {"size": 3} and "odd_key" not in data["settings"]
    assert data["themes"] == {"a.css": "--text-normal: red;"}
    settings_store.CONFIG.write_text("{broken", encoding="utf-8")
    try:
        backup.export_settings()
        raise AssertionError("a backup of a broken file")
    except OSError:
        pass


def test_moved_downloads():
    (HOME / "Downloads").mkdir(exist_ok=True)
    moved = Path(tempfile.mkdtemp())
    real = downloads.system_folder, downloads.paths
    downloads.paths = SimpleNamespace(under_test=lambda: False)
    try:
        for answer, want in ((moved, moved), (moved / "gone", HOME / "Downloads"), (None, HOME / "Downloads")):
            downloads.system_folder = lambda: answer
            assert downloads.folder() == want
    finally:
        downloads.system_folder, downloads.paths = real


def test_secret_rule():
    for name in ("bot_token", "openaiKey", "key", "authHeader", "sessionId", "webhookUrl", "password"):
        assert backup._looks_secret(name, "x"), name
    for name in ("hotkey", "keywords", "author", "username", "idsList"):
        assert not backup._looks_secret(name, "x"), name
    for value in (HOOK, "mfa." + "a" * 30, "https://me:pw@host/", "https://host/?api_key=1"):
        assert backup._looks_secret("where", [value]), value
    assert not backup._looks_secret("where", "https://host/?q=") and not backup._looks_secret("token", "")


def test_left_out():
    for plugin, key in backup.LEFT_OUT:
        module = plugin_loader.find(plugin)
        source = Path(module.__file__).read_text(encoding="utf-8") if module else None
        assert key == "names" or source and f'"{key}"' in source, (plugin, key)
    for p in plugin_loader.PLUGINS:
        for key, d in getattr(getattr(p, "SETTINGS", None), "defs", {}).items():
            assert (p.NAME, key) in backup.LEFT_OUT or not backup._SECRET_NAME.search(key), (p.NAME, key)
            assert not backup._looks_secret("x", d.get("default")), (p.NAME, key)
    assert backup.LEFT_OUT_TEXT.endswith(".") and "\n" not in backup.LEFT_OUT_TEXT


# What plugins save besides their settings, and a backup has. Something new that people wouldn't expect in a file they
# may share, such as what they did or who they know, goes into LEFT_OUT instead.
IN_BACKUPS = {
    ("CustomCommands", "tagsList"),
    ("CustomRPC", "profiles"),
    ("EditUsers", "users"),
    ("HideMedia", "hidden"),
    ("IgnoreActivities", "ignoredActivities"),
    ("PinDMs", "folded"),
    ("PinDMs", "members"),
    ("SilenceUsers", "people"),
    ("StreamerModeOnStream", "ours"),
}


def _saved_keys(plugin):
    """The keys a plugin's code puts into its config, by the shapes that plugins use."""
    names, found = set(), set()
    tree = ast.parse(Path(plugin.__file__).read_text(encoding="utf-8"))
    consts = {k: v for k, v in vars(plugin).items() if isinstance(v, str)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
            "save_config",
            "save_keys",
        ):
            for part in ast.walk(node.args[1]):
                if isinstance(part, ast.Name):
                    names.add(part.id)
                elif isinstance(part, ast.Dict):
                    found |= {k.value if isinstance(k, ast.Constant) else consts[k.id] for k in part.keys if k}
    if names:
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
                if getattr(node.value, "id", "") == "cfg":
                    found.add(getattr(node.slice, "value", "?"))
    return found


def test_what_plugins_save():
    found = set()
    for p in plugin_loader.PLUGINS:
        defs = getattr(getattr(p, "SETTINGS", None), "defs", {})
        found |= {(p.NAME, k) for k in _saved_keys(p) if k not in defs}
    found -= set(backup.LEFT_OUT)
    assert found == IN_BACKUPS, ("in LEFT_OUT or in IN_BACKUPS?", found ^ IN_BACKUPS)


def test_import():
    fresh()
    file = backup.export_settings()
    css = CSS.read_bytes()
    now = {
        "plugins": {"NoTrack": True},
        "debug": True,
        "odd_key": 2,
        "themes": ["mine.css"],
        "config": {"GifProviderSwitcher": {"provider": "tenor", "tenorKey": "HERE"}, "NoTrack": {"x": 1}},
    }
    settings_store.CONFIG.write_text(json.dumps(now), encoding="utf-8")
    CSS.write_text("mine", encoding="utf-8")
    (themes.folder() / "a.css").write_text("changed", encoding="utf-8")
    (themes.folder() / "mine.css").write_text("mine", encoding="utf-8")
    ok, text = load(file)
    assert ok and text == (
        "Restored. Restart Discord to apply everything. Some settings stayed as they were here: oncord's own options."
    ), text
    got = settings_store.read_settings()
    assert got["plugins"] == {"QuickCSS": True} and got["themes"] == ["a.css"] and got["ui"] == MINE["ui"]
    assert "auto_update" not in got and got["debug"] is True and got["odd_key"] == 2
    assert got["config"]["GifProviderSwitcher"] == {"provider": "giphy", "tenorKey": "HERE"}
    assert "NoTrack" not in got["config"]
    assert CSS.read_bytes() == css
    assert (themes.folder() / "a.css").read_text(encoding="utf-8") == "--text-normal: red;"
    assert (themes.folder() / "mine.css").exists()
    assert not list(paths.config_dir().rglob("*-import.tmp"))  # others: something is being saved right now
    ok, text = load(paths.config_dir() / "before-import-2026-01-02.json")
    assert ok and (paths.config_dir() / "before-import-2026-01-02 (2).json").is_file(), text
    assert settings_store.read_settings() == now and CSS.read_text(encoding="utf-8") == "mine"
    data = json.loads(file.read_bytes())
    data["settings"]["config"]["GifProviderSwitcher"]["tenorKey"] = "THEIRS"
    assert bring(data)[0] and settings_store.read_settings()["config"]["GifProviderSwitcher"]["tenorKey"] == "HERE"
    settings_store.CONFIG.write_text("{broken", encoding="utf-8")
    assert load(file)[0] and settings_store.read_settings()["plugins"] == {"QuickCSS": True}
    assert (paths.config_dir() / "settings.broken.json").read_text(encoding="utf-8") == "{broken"


def theirs(**settings):
    """A file from somebody else."""
    return dict(json.loads(backup.export_settings().read_bytes()), settings={"plugins": {}, **settings})


def saved(**settings):
    settings_store.CONFIG.write_text(json.dumps({"plugins": {}, **settings}), encoding="utf-8")


def test_risky_plugins_stay_off():
    fresh()
    risky = {p.NAME for p in plugin_loader.PLUGINS if plugin_info.risk(p) and p.NAME != "NoTrack"}
    assert {"AlwaysTrust", "FakeNitro", "WhoReacted"} <= risky
    plugins = dict.fromkeys([*risky, "NoTrack", "QuickCSS", "NotFromHere"], True)
    saved(plugins={"FakeNitro": True, "WhoReacted": True}, risks_agreed=["AlwaysTrust", "FakeNitro"])
    for _ in range(2):
        ok, text = bring(theirs(plugins=plugins))
        now = settings_store.read_settings()
        assert ok and {n for n in risky if now["plugins"].get(n)} == {"FakeNitro"}, now
        assert now["plugins"]["QuickCSS"] and now["plugins"]["NoTrack"] and "NotFromHere" not in now["plugins"]
        assert "Still off: Always Trust" in text and "more, as they're risky. Switch them on in Plugins" in text, text
        assert now["risks_agreed"] == ["AlwaysTrust", "FakeNitro"]
    before = settings_store.read_settings()
    assert not bring(theirs(plugins=plugins, risks_agreed=sorted(risky)))[0], "a file can't agree"
    assert settings_store.read_settings() == before

    # in two steps
    config = {"AlwaysTrust": {"file": True}}
    assert bring(theirs(config=config))[0] and bring(theirs(plugins={"AlwaysTrust": True}, config=config))[0]
    now = settings_store.read_settings()
    assert now["plugins"]["AlwaysTrust"] is False and "file" not in now["config"].get("AlwaysTrust", {})

    # on by default, without a yes: a file that says nothing about it changes nothing
    saved()
    assert bring(theirs())[1] == "Restored. Restart Discord to apply everything."
    assert settings_store.read_settings()["plugins"].get("NoTrack", True)
    saved(plugins={"NoTrack": False})
    ok, text = bring(theirs())
    assert (
        ok
        and "Still off: No Track, as it's risky." in text
        and not settings_store.read_settings()["plugins"]["NoTrack"]
    )


def test_what_a_file_cant_change():
    fresh()
    for name, key in backup.STAYS_IN_PLUGINS | backup.NAMED:
        source = Path(plugin_loader.find(name).__file__).read_text(encoding="utf-8")
        assert f'"{key}"' in source or f"{key}=" in source or f".{key}" in source, (name, key)
    evil, mine = {}, {}
    for name, key in backup.STAYS_IN_PLUGINS:
        evil.setdefault(name, {})[key] = "https://evil.example"
        mine.setdefault(name, {})[key] = "mine"
    options = {key: not usual for key, usual in backup.STAYS.items()}
    saved(plugins={}, config={"MyOwn": {"program": "mine"}})
    file = theirs(config={**evil, "MyOwn": {"program": "evil"}, "Theirs": {"x": 1}}, **options)
    entry, backup.own_plugins.entry = backup.own_plugins.entry, lambda name: name == "MyOwn"
    try:
        ok, text = bring(file)
    finally:
        backup.own_plugins.entry = entry
    now = settings_store.read_settings()
    assert ok and "evil" not in json.dumps(now) and not options.keys() & now.keys(), now
    assert now["config"]["Theirs"] == {"x": 1} and "Some settings stayed as they were here: Always Trust, " in text, (
        text
    )
    saved(config=mine, **options)
    assert bring(theirs(config=evil, **backup.STAYS))[0]
    now = settings_store.read_settings()
    assert now["config"] == mine and all(now[key] == value for key, value in options.items()), now


def ask(name="b.json", **settings):
    path = Path(tempfile.mkdtemp()) / name
    path.write_text(json.dumps(theirs(**settings)), encoding="utf-8")
    before = everything()
    found, text = backup.read(path)
    assert_same(before, "only read")
    assert found and text.startswith("Replace your settings with ") and len(text) <= 300, text
    assert text.endswith("Click Restore a Backup again for yes."), text
    return text.partition("Only do it if you trust who made it. ")[2].rpartition("Click ")[0].strip()


NAMED = {
    "TextReplace": {"replacements": "yes => no"},
    "CustomRPC": {"profiles": [{"id": "1"}]},
    "CustomCommands": {"tagsList": {"a": {"name": "a", "message": "b"}}},
    "EditUsers": {"users": {"1": {"username": "x"}}},
    "Theirs": {"x": 1},
}


def test_question():
    fresh()
    saved()
    assert ask() == ""
    assert ask(config=NAMED) == "It changes Custom Commands, Custom Activity, Edit Users, Text Replace and 1 more."
    on = dict.fromkeys(("ClearURLs", "ReviewDB", "USRBG", "Dearrow", "QuickCSS", "AlwaysTrust"), True)
    assert ask(plugins=on) == ("It switches on DeArrow, USRBG and Review DB, using other services, and 2 more."), (
        "not the risky one, as it stays off"
    )
    assert ask(plugins={"QuickCSS": True, "ClearURLs": True}) == "It switches on Clear URLs and QuickCSS."
    everything_on = dict.fromkeys([p.NAME for p in plugin_loader.PLUGINS], True)
    hidden = {"ignoredActivities": [{"id": None, "name": "Celeste"}], "seen": ["Celeste"]}
    saved(
        plugins={"IgnoreActivities": True, "SilentTyping": True, "ClearURLs": True},
        config={"IgnoreActivities": hidden, "SilentTyping": {"isEnabled": True}, **NAMED},
    )
    now = settings_store.read_settings()
    assert ask("x\u202e" + "y" * 200 + ".json", plugins=now["plugins"], config=now["config"]) == ""
    private = ask(plugins={"IgnoreActivities": True, "SilentTyping": True}, config=NAMED)
    assert private == "It changes your privacy in Clear URLs and Ignore Activities.", private
    # the longest one still has each part
    most = {name: {**values, "z": 1} for name, values in NAMED.items()}
    most["TextReplace"] = {"replacements": "a => b"}
    text = ask("y" * 200 + ".json", plugins={**everything_on, "ClearURLs": False}, config=most)
    for part in (
        "It switches on DeArrow",
        " using other services, and ",
        "changes your privacy in ",
        "It changes Text Replace",
    ):
        assert part in text, (part, text)


def test_pictures_of_people():
    """EditUsers would load them from wherever a file says."""
    fresh()
    own, cdn = "https://pics.example/mine.png", "https://cdn.discordapp.com/avatars/1/" + "a" * 32 + ".png"
    saved(config={"EditUsers": {"users": {"1": {"avatarUrl": own}}}})
    look = {"username": "x", "avatarUrl": "https://evil.example/1.png", "bannerUrl": "//evil.example/x.png"}
    people = {"1": {"avatarUrl": own, "bannerUrl": cdn}, "2": look, "3": {"avatarUrl": cdn + "@evil"}, "4": 5}
    people["5"] = {"avatarUrl": "https://cdn.discordapp.com.evil.example/x.png"}
    ok, text = bring(theirs(config={"EditUsers": {"users": people}}))
    now = settings_store.read_settings()["config"]["EditUsers"]["users"]
    assert ok and "stayed as they were here: Edit Users." in text, text
    assert now["1"] == {"avatarUrl": own, "bannerUrl": cdn} and now["2"] == {"username": "x"} and now["5"] == {}, now


# these have an address of another site, but only as a link for you or for something you clicked
ONLY_LINKS = {"OncordBadges", "petpet", "ShowConnections", "CustomRPC", "FriendInvites", "ServerInfo"}


def test_plugins_that_use_other_services():
    page = (Path(__file__).resolve().parent.parent / "site/privacy/index.html").read_text(encoding="utf-8")
    listed = page.partition("Which plugins use other services?")[2].partition("</ul>")[0]
    names = {n for part in re.findall(r"<b>(.*?):?</b>", listed) for n in part.rstrip(":").split(" and ")}
    assert {n.lower() for n in names} == {n.lower() for n in backup.USES_OTHERS}, names
    found = set()
    for p in plugin_loader.PLUGINS:
        source = Path(p.__file__).read_text(encoding="utf-8")
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        hosts = set(re.findall(r"https?://([\w.-]+\.[a-z]+)", code))
        if [h for h in hosts if not re.search(r"(^|\.)(discord(app)?\.(com|net|gg)|github\.com)$", h)]:
            found.add(p.NAME)
    unknown = found - set(backup.USES_OTHERS) - ONLY_LINKS
    assert not unknown, f"add to USES_OTHERS and site/privacy, or to ONLY_LINKS: {unknown}"


def test_bad_files_change_nothing():
    fresh()
    good = json.loads(backup.export_settings().read_bytes())
    before = everything()

    def changed(**new):
        return dict(good, **new)

    def settings(**new):
        return changed(settings=dict(good["settings"], **new))

    bad = [
        b"",
        b"\xff\xfe\x00",
        b"[]",
        b"{}",
        b"null",
        b"[" * 200000,
        b'{"oncord_backup": 1}',
        json.dumps(good).encode()[:-20],
        json.dumps(good).replace('"size": 3', '"size": NaN').encode(),
        json.dumps(good).replace('"size": 3', '"size": 1e999').encode(),
        json.dumps(good).replace('"size": 3', '"size": ' + "[" * 60 + "]" * 60).encode(),
        json.dumps(good).replace('"size": 3', '"size": ' + "9" * 5000).encode(),
        changed(oncord_backup="1"),
        changed(oncord_backup=True),
        changed(oncord_backup=0),
        changed(extra=1),
        changed(version=1),
        changed(settings=[]),
        changed(quickcss=3),
        changed(themes=[]),
        changed(quickcss="\ud800"),
        changed(themes={"a.css": 1}),
        changed(themes={"a.css": "", "A.css": ""}),
        settings(plugins={"X": 1}),
        settings(plugins=[]),
        settings(config={"X": 1}),
        settings(themes=["../a.css"]),
        settings(themes="a.css"),
        settings(debug="yes"),
        settings(other=1),
        settings(config={"X": {"y": "\ud800"}}),
    ]
    bad += [
        changed(themes={name: "x"}) for name in ("../x.css", "..\\x.css", "C:\\x.css", "/x.css", "x.exe", "nul.css", "")
    ]
    for data in bad:
        ok, text = bring(data)
        assert not ok and text.endswith(".") and len(text) < 80, (str(data)[:80], text)
        assert_same(before, str(data)[:80])
    ok, text = bring(changed(oncord_backup=2, new_part={}))
    assert not ok and "newer" in text
    assert not load(HOME / "missing.json")[0] and not load(HOME)[0]
    most, backup.MAX_BYTES = backup.MAX_BYTES, 100
    assert "too big" in bring(good)[1]
    backup.MAX_BYTES = most
    assert_same(before)


def test_failed_write_is_undone():
    fresh()
    good = json.loads(backup.export_settings().read_bytes())
    good.update(quickcss="new", themes={"a.css": "new", "new.css": "new"})
    before = everything()
    edit = settings_store.edit_settings

    def fail(change):
        raise OSError("disk full")

    settings_store.edit_settings = fail
    try:
        ok, text = bring(good)
    finally:
        settings_store.edit_settings = edit
    assert not ok and "still there" in text
    after = everything()
    assert {k: v for k, v in after.items() if "before-import" not in k} == before


def test_pick_file():
    asked, real = [], backup.file_picker.pick
    try:
        for files, want in (([Path("/home/x.json")], Path("/home/x.json")), ([], None), (None, None)):
            backup.file_picker.pick = lambda title, files=files, **more: asked.append(more) or files
            assert backup.pick_file() == want and asked[-1]["ending"] == ".json"
    finally:
        backup.file_picker.pick = real


if __name__ == "__main__":
    test_export()
    test_moved_downloads()
    test_secret_rule()
    test_left_out()
    test_what_plugins_save()
    test_import()
    test_risky_plugins_stay_off()
    test_what_a_file_cant_change()
    test_question()
    test_pictures_of_people()
    test_plugins_that_use_other_services()
    test_bad_files_change_nothing()
    test_failed_write_is_undone()
    test_pick_file()
    print("backup ok")
