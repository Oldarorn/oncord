# SPDX-License-Identifier: GPL-3.0-or-later
"""Themes as text (core/theme_codes.py, core/theme_share.py): copying, pasting, undo, and themes made to do harm."""

import ast
import base64
import faulthandler
import json
import os
import pathlib
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["XDG_CONFIG_HOME"] = os.environ["ONCORD_DATA_DIR"] = tmp.name
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(ROOT / "core"))
import backgrounds
import colours
import gradients
import readable
import theme_codes as T
import theme_share as S
from shades import OVER_CHAT, contrast, lighter

import clock
import desktop
import menus
import oncord  # noqa: F401
import oncord_native
import plugin_loader
import settings_page
import settings_store

Q = plugin_loader.find("QuickCSS")
assert str(Q.CSS).startswith(tmp.name) and str(settings_store.CONFIG).startswith(tmp.name)

# From v0.2.9. Never change it: people keep their themes, so it has to work in every later version
OF_029 = (
    "oncord-theme dark all=#0b3038-#1f2c63-#43206a text=#f3ecff faded=#b7a9cf links=#ff9ebc buttons=#b8436b "
    "servers=#402060 channels=#0d2540-#0e4d52 messages=#2f1b4e-#6a2549-#7d3f2b/180"
)
PARTS_029 = {
    "all": ((0x0B3038, 0x1F2C63, 0x43206A), 135),
    "text": ((0xF3ECFF,), None),
    "faded": ((0xB7A9CF,), None),
    "links": ((0xFF9EBC,), None),
    "buttons": ((0xB8436B,), None),
    "servers": ((0x402060,), None),
    "channels": ((0x0D2540, 0x0E4D52), 135),
    "messages": ((0x2F1B4E, 0x6A2549, 0x7D3F2B), 180),
}
APPLIED = "Theme applied: 5 colours and 3 gradients. "
FADED = "oncord-theme chat=#101018 lists=#f0f0f0 faded=#404048"  # hard to read, but not impossible to undo
clipboard = {"text": ""}
said = []
S.copy_text = lambda text: clipboard.update(text=text) or True
S.paste_text = lambda most: clipboard["text"] and clipboard["text"][:most]
S.notices.show_notice = lambda title, text: said.append(text)


def later(seconds=S.DOUBLE):
    """As if that much time had gone by."""
    for since in (S._asked, S._undone):
        since["since"] -= seconds


def is_theme(number):
    clock._yours()["theme"] = number


def fresh(**more):
    is_theme(clock.DARKER)
    colours.save_all(dict.fromkeys((*S._KEYS, backgrounds.KEY, S.UNDO)) | more)
    if not plugin_loader.is_on("QuickCSS"):
        colours.switch_on()
    Q.sync()
    S._found.clear()
    S._asked["about"] = None
    later()


def use(text):
    return S.use(T.read(text) or (None, {}))


def undo():
    later()
    return S.undo()


def test_there_and_back():
    assert T.read(OF_029) == (1, PARTS_029) and T.write(1, PARTS_029) == OF_029
    # the tables are the page's own
    assert set(T.COLOURS) == set(colours.PARTS) and set(T.EITHER) == set(colours.ONLY)
    assert {str(turn) for turn in T.DIRECTIONS} == set(gradients.DIRECTIONS) and T.USUAL in T.DIRECTIONS
    assert tuple(T.BASES.values()) == (clock.DARK, clock.LIGHT, clock.DARKER, clock.MIDNIGHT)
    blend = ((0xFFFFFF,) * gradients.PICKS, 180)
    most = dict.fromkeys(T.COLOURS, ((0,), None)) | dict.fromkeys(("all", *T.EITHER), blend)
    text = T.write(4, most)
    assert T.read(text) == (4, most) and len(text) < 600, len(text)


def test_written_by_hand():
    want = (1, {"text": ((0xF3ECFF,), None), "servers": ((0x5A1020, 0x102A60), 90)})
    for text in (
        "oncord-theme dark text=#f3ecff servers=#5a1020-#102a60/90",
        "ONCORD-Theme  Dark\n text=#F3ECFF\r\n\tservers = #5A1020-#102A60/90",
        "`oncord-theme dark text=f3ecff servers=5a1020-102a60/90`",
        "```\noncord-theme dark\ntext=#f3ecff\nservers=#5a1020-#102a60/90\n```",
        "look: **oncord-theme dark text=#f3ecff servers=#5a1020-#102a60/90**, nice?",
        "oncord-theme dark, text=#f3ecff, servers=#5a1020-#102a60/90.",
        "oncord-theme dark text=#000000 sparkle=#123456 text=#f3ecff glow=9 servers=#5a1020-#102a60/90-",
    ):
        assert T.read(text) == want, text
    for text in ("", "hi", "my-oncord-theme text=#ffffff", "oncord-themes text=#ffffff", "text=#ffffff"):
        assert T.read(text) is None, text
    for word in (
        *("text=#fff", "text=red", "text=#12345g", "text=#1234567", "text=", "text=#ffffff-#000000"),
        *("all=#ffffff", "all=" + "-".join(["#ffffff"] * 5), "see=50", "servers=#fff-#000", "text=url(#ffffff)"),
    ):
        assert T.read(f"oncord-theme dark {word}") == (1, {}), word
    assert T.read("oncord-theme servers=#000000-#ffffff/33")[1] == {"servers": ((0, 0xFFFFFF), T.USUAL)}
    assert T.read("oncord-theme text=#ffffff it's dark") == (None, {"text": ((0xFFFFFF,), None)})


def test_only_what_is_visible():
    theme = "oncord-theme chat=#101820"
    for text in (
        f'[Cute cats](https://x.test "{theme}")',
        f"[Cute cats](https://x.test '{theme}') hi",
        "[Cute cats](https://x.test/?oncord-theme&chat=101820)",
        f'[a](<https://x.test> "b) {theme}")',
        f"||{theme}||",
        f"look || {theme}",
        "https://x.test/?oncord-theme&chat=101820",
        "```oncord-theme\nchat=#101820\n```",
    ):
        assert not (T.read(text) or (None, {}))[1], text
    for text in (f"{theme} from [here](https://x.test)", f"[{theme}](https://x.test)", f"https://x.test {theme}"):
        assert T.read(text)[1] == {"chat": ((0x101820,), None)}, text


def test_two_in_a_message():
    assert T.read("oncord-theme is cool: oncord-theme light text=#010203")[0] == 2
    assert T.read("oncord-theme text=#010203 or oncord-theme text=#ffffff")[1] == {"text": ((0x010203,), None)}


def test_cut():
    """Only has less in it."""
    for n in range(len(OF_029)):
        for part, (codes, _turn) in (T.read(OF_029[:n]) or (None, {}))[1].items():
            assert codes == PARTS_029[part][0][: len(codes)], n


def test_long():
    assert T.read("x " * T.MOST_TEXT + OF_029) is None
    started = time.monotonic()
    for piece in ("oncord-theme ", "a=", "= ", "text=#ffffff-", " ", "-", "#", "\0", "`", "🎨"):
        T.read(piece * 10**6)
        T.read("oncord-theme " + piece * 10**6)
    assert time.monotonic() - started < 2


def random_text(rng):
    """Half of it nearly right."""
    names = (*T.COLOURS, *T.EITHER, "all", "see", "window", "plugins", "__class__", "../x", "")

    def code():
        return f"#{rng.choice((0, 0xFFFFFF, 0xF87E7A, rng.getrandbits(24), rng.getrandbits(24))):06x}"

    def word():
        kind = rng.randrange(12)
        if kind == 0:
            return "".join(
                chr(rng.choice((rng.randrange(128), rng.randrange(0x3000)))) for _ in range(rng.randrange(30))
            )
        if kind == 1:
            return rng.choice(
                ("url(http://x.test/a.png)", "text=url(x)", "@everyone", "<#1>", "text=#-1", "--x:1;", "all=#")
            )
        blend = "-".join(code() for _ in range(rng.choice((1, 1, 1, 2, 3, 4, 5))))
        return f"{rng.choice(names)}={blend}{rng.choice(('', '', '/90', '/999', '/x', '/-1'))}"

    return " ".join(
        [
            "oncord-theme",
            rng.choice(("dark", "light", "DARKER", "5", "")),
            *(word() for _ in range(rng.randrange(1, 14))),
        ]
    )


def test_only_names_and_numbers():
    rng = random.Random(1)
    for _ in range(2000):
        base, parts = T.read(random_text(rng)) or (None, {})
        assert base in (None, 1, 2, 3, 4) and len(parts) <= 16
        for part, (codes, turn) in parts.items():
            assert all(type(code) is int and 0 <= code <= 0xFFFFFF for code in codes)
            assert (part in (*T.COLOURS, *T.EITHER) and len(codes) == 1 and turn is None) or (
                part in ("all", *T.EITHER) and 2 <= len(codes) <= 4 and turn in T.DIRECTIONS
            )


def test_no_way_out():
    """Neither file can get at more than it needs. Whoever has to change these lists: read docs/theme-codes.md first."""
    trees = {
        name: ast.parse((ROOT / "core" / f"{name}.py").read_text(encoding="utf-8"))
        for name in ("theme_codes", "theme_share")
    }
    imports = {
        name: {
            alias.name if isinstance(node, ast.Import) else f"{node.module}.{alias.name}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }
        for name, tree in trees.items()
    }
    assert imports["theme_codes"] == {"re"}, imports
    assert imports["theme_share"] == {
        *("itertools", "sys", "threading", "time", "backgrounds", "colours", "gradients", "theme_codes"),
        *("shades.CHAT", "shades.OVER_CHAT", "shades.contrast", "shades.lighter", "clock", "menus", "notices"),
        *("oncord_native", "phoenix_fit", "plugin_loader", "themes", "desktop.copy_text", "desktop.paste_text"),
        *("discord_data.top_messages", "logs.log", "logs.what", "plugin_tools.Recent"),
        *("theme_files.paused", "theme_files.resume"),
    }, imports
    never = {"eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "globals", "vars", "input"}
    for name, tree in trees.items():
        assert not never & {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}, name
        reached = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        assert not reached & {
            "open",
            "write_text",
            "write_bytes",
            "read_text",
            "urlopen",
            "Popen",
            "system",
            "modules",
        }, name


def test_checked_twice():
    """Even if the reader let something through."""
    fresh(colours={"chat": "2a1f3d"})
    was = settings_store.CONFIG.read_bytes()
    for bad in (
        *({"plugins": ((1,), None)}, {"../x": ((1,), None)}, {"text": ((-1,), None)}, {"text": ((1 << 24,), None)}),
        *({"text": (("ffffff",), None)}, {"text": ((True,), None)}, {"text": ((1, 2), 90)}, {"all": ((1,), None)}),
        *({"all": ((1, 2), 91)}, {"all": ((1, 2), "90")}, {"servers": ((1,) * 5, 90)}, {"servers": ((), None)}, {}),
    ):
        assert S.use((None, bad)) == S.EMPTY, bad
    assert settings_store.CONFIG.read_bytes() == was
    assert S.use((99, {"text": ((0xFFFFFF,), None)})).startswith("Theme applied")


def test_only_colours_change():
    """60 themes, with every plugin on and a lot saved: the look changes, and nothing else. All that is needed
    to go back, and Discord's red, can be read with each one."""
    rng, taken = random.Random(2), {"used": 0, S.TOO_HARD: 0, S.HARD: 0}
    fresh()

    def fill(data):
        data["plugins"] = dict.fromkeys((*(path.name for path in (ROOT / "plugins").iterdir()), "QuickCSS"), True)
        data["config"].update(
            {"NoTrack": {"token": "x"}, "~themes": {"on": ["a.css"]}, "MessageLogger": {"colours": "1"}}
        )
        data["config"]["QuickCSS"].update(pictures={"window": {"strength": 5}}, other=[1])
        data["theme_undo"] = "not mine"

    settings_store.edit_settings(fill)

    def rest():
        data = json.loads(settings_store.CONFIG.read_text(encoding="utf-8"))
        for key in (*S._KEYS, S.UNDO):
            data["config"]["QuickCSS"].pop(key, None)
        return data

    def never(*_a, **_k):
        raise AssertionError("a theme asked for something")

    before = rest()
    kept = socket.socket.connect, socket.create_connection, urllib.request.urlopen, subprocess.Popen.__init__
    socket.socket.connect = socket.create_connection = urllib.request.urlopen = subprocess.Popen.__init__ = never
    switch, plugin_loader.is_on = plugin_loader.is_on, lambda _name: True  # the others aren't started here
    try:
        for n in range(60):
            theme = rng.choice((1, 2, 3, 4))
            is_theme(theme)
            text = random_text(rng)
            answer = use(text)
            if answer == S.HARD:
                taken[answer] += 1
                later()
                answer = use(text)
            assert answer in (S.TOO_HARD, S.EMPTY, S.SAME) or re.fullmatch(
                r"Theme applied: [\d colurgadients]+\. Undo brings your old look back", answer
            ), (text, answer)
            kind = "used" if answer.startswith("Theme applied") else answer
            taken[kind] = taken.get(kind, 0) + 1
            assert rest() == before, (n, text)
            if answer.startswith("Theme applied"):
                Q.sync()
                drawn = Q.with_picks({})
                for words, usual, places in (
                    ("interactive-text-default", "faded", ("background-surface-higher",)),
                    ("text-strong", "text", ("background-base-lowest", "background-secondary-alt")),
                    ("text-feedback-critical", "red", ("background-surface-higher", "background-base-lower")),
                    ("control-primary-text-default", "text", ("control-primary-background-default",)),
                ):
                    for behind in places:
                        if behind in drawn:
                            front = drawn[words] >> 8 if words in drawn else S.USUAL[usual][theme]
                            assert contrast(front, drawn[behind] >> 8) >= 2.4, (text, words, behind)
        for line in oncord_native.STATE.read_text(encoding="utf-8").splitlines():
            assert "x.test" not in line
    finally:
        socket.socket.connect, socket.create_connection, urllib.request.urlopen, subprocess.Popen.__init__ = kept
        plugin_loader.is_on = switch
    assert min(taken["used"], taken[S.TOO_HARD], taken[S.HARD]) > 0, taken
    settings_store.edit_settings(lambda data: data.update(plugins={"QuickCSS": True}))


def test_red_stays_out_of_reach():
    """No name of a theme sets a colour of a warning."""
    reach = {token for part in colours.PARTS.values() for token in part[3]}
    every = colours.tokens(dict.fromkeys(colours.PARTS, "123456"), lambda _part=None: None)
    assert not [t for t in reach | set(every) if re.search("critical|danger|warning|dnd", t)]
    assert any("text-feedback-critical" in names for *_rest, names in readable.TEXTS)


def test_paste_and_undo():
    before = {"chat": "2a1f3d", "text": "ffffff"}
    changed = {"set": "aurora", "angle": 90, "colours": ["0b3038", "1f2c63"]}
    fresh(colours=before, gradient=changed)
    clipboard["text"] = f"try this `{OF_029}`"
    assert S.paste() == APPLIED + "Undo brings your old look back", S.paste()
    assert S.look() == PARTS_029 and "@&main" in Q.state["merged"]
    assert colours.gradient("channels")["set"] == "lagoon" and colours.gradient("messages")["set"] == "sunset"
    assert S.paste() == S.SAME and len(colours.saved(S.UNDO)) == 1 and S.rows("~share")[1][3] == "1"
    assert use("oncord-theme chat=#010203") == "Theme applied: 1 colour. Undo brings your old look back"
    assert S.look()["chat"] == ((0x010203,), None) and "all" not in S.look()
    assert undo() == S.BACK and S.look() == PARTS_029
    assert undo() == S.BACK and colours.saved("colours") == before and colours.saved("gradient") == changed
    assert undo() == S.NO_UNDO and S.rows("~share")[1][3] == "0" and colours.saved(S.UNDO) is None


def test_undo_loses_nothing():
    fresh(colours={"chat": "2a1f3d"})
    use("oncord-theme chat=#101820")
    colours.change("links", "aabbcc")
    assert undo() == S.BACK_CHANGED and colours.picked() == {"chat": "2a1f3d"}
    assert undo() == S.CHANGES_BACK and colours.picked().items() >= {"chat": "101820", "links": "aabbcc"}.items()
    assert undo() == S.BACK and colours.picked() == {"chat": "2a1f3d"} and not S.can_undo()
    # two clicks at once go back once
    use("oncord-theme chat=#101820")
    use("oncord-theme chat=#201820")
    later()
    assert S.undo() == S.undo() == S.BACK and colours.picked()["chat"] == "101820"
    # but one after another theme is a new one
    use("oncord-theme chat=#301820")
    assert S.undo() == S.BACK and colours.picked()["chat"] == "101820"
    # the first look stays after many themes
    fresh(colours={"chat": "2a1f3d"})
    for n in range(S.MOST_UNDO + 5):
        use(f"oncord-theme chat=#{n:02x}0000")
    assert len(colours.saved(S.UNDO)) == S.MOST_UNDO
    assert [undo() for _ in range(S.MOST_UNDO)] == [S.BACK] * S.MOST_UNDO and colours.picked() == {"chat": "2a1f3d"}
    colours.save(["x", {"colours": "no", "on": True}, 7], S.UNDO)  # changed by hand
    assert undo() == S.BACK_CHANGED and S.look() == {}


def test_nothing_changes():
    fresh(colours={"chat": "2a1f3d"})
    was = settings_store.CONFIG.read_bytes()
    for text, answer in (("hello", S.NO_THEME), ("", S.NO_THEME), ("oncord-theme dark see=3", S.EMPTY)):
        clipboard["text"] = text
        assert S.paste() == answer, text
    clipboard["text"] = None
    assert S.paste().startswith("oncord can't read your clipboard")
    clipboard["text"] = ""

    def full(*_a, **_k):
        raise OSError(28, "no space left")

    write, settings_store.write_atomic = settings_store.write_atomic, full
    try:
        assert use(OF_029) == S.NOT_SAVED
    finally:
        settings_store.write_atomic = write
    assert settings_store.CONFIG.read_bytes() == was and colours.picked() == {"chat": "2a1f3d"}


def test_while_themes_are_paused():
    """ "no-themes" is there after a theme stopped oncord. Using a shared one ends that, or nothing would show."""
    fresh()
    off = Q.CSS.parent / "no-themes"
    use(OF_029)
    for make in (off.mkdir, off.touch):
        make()
        Q.sync()
        assert not Q.PALETTE.read_text(encoding="utf-8")
        later()
        said_now = use(OF_029)
        assert said_now.startswith(APPLIED), said_now
        assert not off.exists()
        Q.sync()
        assert Q.PALETTE.read_text(encoding="utf-8")


def test_a_strange_clipboard():
    """Endless, or no text."""
    if not sys.platform.startswith("linux"):
        return
    kept = {key: os.environ.get(key) for key in ("PATH", "DISPLAY", "WAYLAND_DISPLAY")}
    with tempfile.TemporaryDirectory() as folder:
        tool = pathlib.Path(folder) / "xclip"
        os.environ.update(PATH=f"{folder}:{kept['PATH']}", DISPLAY=":0")
        os.environ.pop("WAYLAND_DISPLAY", None)
        try:
            for what_, want in (
                ("yes 'oncord-theme text=#ffffff'", True),
                ("cat /dev/zero", False),
                ("cat /dev/urandom", False),
            ):
                tool.write_text(f"#!/bin/sh\nexec {what_}\n", encoding="utf-8")
                tool.chmod(0o755)
                got = desktop.paste_text(T.MOST_TEXT)
                assert len(got) <= T.MOST_TEXT and bool(T.read(got)) == want, what_
        finally:
            for key, value in kept.items():
                os.environ.pop(key, None)
                if value is not None:
                    os.environ[key] = value


def test_switched_off():
    fresh(colours={"chat": "2a1f3d"})
    colours.switch_off()
    assert S.copy() == S.SWITCHED_OFF
    use(OF_029)
    assert plugin_loader.is_on("QuickCSS") and S.copy().startswith("Copied")
    undo()
    assert not plugin_loader.is_on("QuickCSS") and colours.picked() == {"chat": "2a1f3d"}


def test_pictures():
    """They aren't in a theme, and stay when one is used."""
    fresh()
    assert S.copy() == S.NOTHING
    name = "0123456789abcdef"
    backgrounds.folder().mkdir(parents=True, exist_ok=True)
    (backgrounds.folder() / f"{name}.webp").write_bytes(b"x")
    mine = {"file": name, "size": [10, 10], "strength": 30}
    pictures = {"window": mine, "members": mine, "threads": {"strength": 5}}
    fresh(colours={"chat": "2a1f3d"}, pictures=pictures)
    assert S.copy() == f"{S.COPIED}. Your picture isn't in it"
    assert clipboard["text"] == "`oncord-theme darker chat=#2a1f3d`"
    use(OF_029)
    undo()
    assert backgrounds.pictures() == pictures
    Q.CSS.write_text(":root { --background-primary: #010203; --secret-home: /home/x }", encoding="utf-8")
    Q.state["mtime"] = None
    Q.sync()
    switch, plugin_loader.is_on = plugin_loader.is_on, lambda _name: True
    assert S.copy() == f"{S.COPIED}. Your picture, CSS and ClientTheme colours aren't in it"
    plugin_loader.is_on = switch
    assert clipboard["text"] == "`oncord-theme darker chat=#2a1f3d`"
    Q.CSS.write_text("", encoding="utf-8")
    fresh()


def test_what_does_not_show():
    """A colour under a gradient isn't in the text."""
    fresh(
        colours={"chat": "2a1f3d", "links": "7ec8ff", "servers": "402060"},
        gradient={"set": "aurora", "angle": 135, "colours": ["0b3038", "43206a"]},
        gradients={"servers": {"set": "", "angle": 90, "colours": ["5a1020", "102a60"]}},
    )
    S.copy()
    assert clipboard["text"] == "`oncord-theme darker all=#0b3038-#43206a links=#7ec8ff servers=#5a1020-#102a60/90`"


def test_readable():
    """A theme that hides text asks for a second click. One that hides the way back isn't used at all."""
    for theme, text, answer in (
        (3, "chat=#101018", None),
        (3, "chat=#ffffff", S.TOO_HARD),  # oncord makes the text dark, also in the lists
        (3, "text=#202020", S.TOO_HARD),
        (2, "text=#202020", None),
        (2, "text=#ffffff", S.TOO_HARD),
        (3, "chat=#101010 text=#181818", S.TOO_HARD),
        (3, "chat=#1a1a1e faded=#28282d", S.TOO_HARD),  # Undo Theme in the menu
        (3, "panel=#f87e7a", S.TOO_HARD),
        (3, "messages=#e06a66", S.TOO_HARD),  # red text in the chat
        (3, "members=#f0f0f0", S.HARD),
        (2, "members=#f0f0f0", None),
        (3, "bar=#ffffff", S.HARD),
        (3, "bar=#81828a faded=#81828a text=#ffffff", S.HARD),
        (3, "links=#1c1c20", S.HARD),
        (3, "mentions=#1c1c20", S.HARD),
        (3, "text=#808080 members=#595959-#595959", S.HARD),  # drawn no lighter than that
        (3, "members=#ffff00-#ffff00", S.HARD),
        (3, "members=#101018-#203040", None),
        (3, "servers=#ffffff", S.HARD),
        (3, "channels=#efeff1", S.HARD),
        (3, "lists=#d22d39", S.HARD),  # the red of unread badges
        (3, "links=#efeff1", S.HARD),  # no longer looks like a link
        (3, "text=#f08080", S.HARD),  # as Report
        (3, "faded=#f87e7a", S.HARD),
        (3, "chat=#202430 lists=#202430 panel=#202430 bar=#202430 text=#eeeeee faded=#999999", None),
    ):
        fresh(colours={"links": "7ec8ff"})
        is_theme(theme)
        text = "oncord-theme " + text
        got = use(text)
        assert got == answer if answer else got.startswith("Theme applied"), (theme, text, got)
        assert S.can_undo() == (not answer)
        if not answer:
            continue
        assert S.look() == {"links": ((0x7EC8FF,), None)} and use(text) == answer  # a double click
        later()
        assert use(text).startswith("Theme applied") if answer == S.HARD else use(text) == answer, text
    fresh()
    assert use("oncord-theme bar=#ffffff") == S.HARD == use("oncord-theme links=#1c1c20")
    later()
    assert use("oncord-theme bar=#ffffff") == S.HARD  # another one was in between
    later(S.ASK_FOR)
    assert use("oncord-theme bar=#ffffff") == S.HARD
    for theme in (1, 2, 3, 4):
        is_theme(theme)  # the ready-made ones never ask
        assert not S.hard_to_read({})
        for name in colours.SETS:
            assert not S.hard_to_read({"colours": colours.set_colours(name)}), name
        for name, (_label, angle, codes) in gradients.SETS.items():
            own = {"set": name, "angle": angle, "colours": codes.split()}
            assert not S.hard_to_read({"gradient": own}), name
            assert not S.hard_to_read({"gradients": dict.fromkeys(colours.ONLY, own)}), name


def test_a_double_click():
    """Each click has a thread of its own."""
    fresh(colours={"chat": "2a1f3d"})
    clipboard["text"] = "oncord-theme bar=#ffffff"
    said.clear()
    for _ in range(2):
        S.press(S.paste)
    for thread in threading.enumerate():
        if thread.name == "oncord-theme":
            thread.join()
    assert said == [S.HARD] * 2 and colours.picked() == {"chat": "2a1f3d"}


def test_light_and_dark():
    """A theme that couldn't be read on a light or on a dark Discord brings the backgrounds it needs."""
    dark, light = "oncord-theme dark text=#f3ecff", "oncord-theme light members=#f0f0f0"
    fresh()
    assert use(dark).startswith("Theme applied: 1 colour.")
    behind = {part: f"{S.USUAL[part][clock.DARKER]:06x}" for part in colours.BEHIND}  # as they are now
    assert colours.picked() == behind | {"text": "f3ecff"} and use(dark) == S.SAME
    fresh()
    is_theme(clock.LIGHT)
    assert use(dark).startswith("Theme applied: 1 colour.")
    behind = {"chat": "323339", "lists": "2c2d32", "panel": "36373e", "bar": "393a41"}
    assert colours.picked() == behind | {"text": "f3ecff"} and use(dark) == S.SAME
    undo()
    assert colours.picked() == {}
    fresh()
    use(light)
    assert colours.picked()["chat"] == "fbfbfb" and colours.picked()["members"] == "f0f0f0"
    fresh()
    assert use("oncord-theme buttons=#b8436b").startswith("Theme applied") and list(colours.picked()) == ["buttons"]
    fresh()
    is_theme(clock.LIGHT)  # a gradient behind everything has its own text
    assert use("oncord-theme dark all=#0b3038-#43206a").startswith("Theme applied: 1 gradient.")
    assert colours.picked() == {}


# what Discord paints with: (text, whose usual colour it has, least contrast, tokens behind it)
SEEN = (
    ("text-default", "text", 3, ("background-base-lower", "&main", "&members", "&thread", "chat-background-default")),
    ("text-strong", "text", 3, ("background-base-lowest", "&sidebar", "&rail", "background-secondary-alt", "&panel")),
    ("interactive-text-default", "faded", 2, ("background-surface-higher",)),
    ("text-muted", "faded", 2, ("background-base-lowest", "background-secondary-alt")),
    ("channel-text-area-placeholder", "faded", 2, ("chat-background-default",)),
    ("text-link", "links", 2, ("background-base-lower", "&main")),
    ("text-feedback-critical", "red", 2.4, ("background-surface-higher", "background-base-lower", "&main")),
)
PART = {"background-base-lower": "chat", "background-base-lowest": "lists", "chat-background-default": "bar"}


def seen_wrong(theme):
    """What of SEEN can't be read of the look that is on, with that one of Discord's themes."""
    drawn = Q.with_picks(colours.tokens())
    for text, usual, least, places in SEEN:
        words = drawn[text] >> 8 if text in drawn else S.USUAL[usual][theme]
        for place in places:
            piece = drawn.get("@" + place)
            if piece:
                behind = [rgb for rgb, _at in piece.stops]
                if place[0] == "&":
                    front = drawn.get("text-default", S.USUAL["text"][theme] << 8) >> 8
                    behind = [gradients.fitting(rgb, front) for rgb in behind]
            elif place in drawn:
                behind = [drawn[place] >> 8]
            elif place[0] == "&":
                continue
            elif place == "background-surface-higher":
                behind = [lighter(S.USUAL["chat"][theme] << 8, OVER_CHAT[place]) >> 8]
            else:
                behind = [S.USUAL[PART.get(place, "panel")][theme]]
            if any(contrast(words, rgb) < least for rgb in behind):
                return text, place
    return None


def test_a_switch_later():
    """Whatever was used without a question can be read with each of Discord's themes, also when that changes later."""
    rng, taken = random.Random(9), 0
    for n in range(150):
        fresh()
        is_theme(rng.choice((1, 2, 3, 4)))
        names = rng.sample((*T.COLOURS, *T.EITHER, "all"), rng.choice((1, 1, 1, 2, 2, 3, 4, 6)))
        parts = {}
        for name in names:
            many = 1 if name in T.COLOURS else rng.randrange(2, 5) if name == "all" else rng.choice((1, 1, 2, 3))
            codes = tuple(
                rng.choice(
                    (rng.choice((0xFFFFFF, 0, 0x808080, 0xF87E7A)), rng.randrange(256) * 0x10101, rng.getrandbits(24))
                )
                for _ in range(many)
            )
            parts[name] = (codes, None if many == 1 else rng.choice(T.DIRECTIONS))
        text = T.write(rng.choice((None, 1, 2, 3, 4)), parts)
        if n < 5:
            text = (
                "oncord-theme dark text=#f3ecff faded=#b7a9cf links=#ff9ebc",
                "oncord-theme light text=#111111 faded=#444444 links=#003070 mentions=#101040",
                "oncord-theme messages=#1a1a1e",
                "oncord-theme dark links=#7ec8ff",
                "oncord-theme lists=#121214 panel=#202024",
            )[n]
        if not use(text).startswith("Theme applied"):
            assert n >= 5, text
            continue
        taken += 1
        for theme in (1, 2, 3, 4):
            assert not seen_wrong(theme), (text, theme, seen_wrong(theme))
    assert taken > 25, taken


def test_gradients_near_an_edge():
    """Each of them ends, and at once. An endless loop would stop the whole proxy, and again at every start."""
    faulthandler.dump_traceback_later(60, exit=True)
    try:
        edges = [0x00007F, 0x000080, 0x7F7F7F, 0x808080, 0x000000, 0xFFFFFF, 0x0000FF, 0xFFFF00]
        sets = [(a, b) for a in edges for b in edges]
        rng = random.Random(4)
        sets += [
            tuple(rng.choice(edges) + rng.choice((0, 0, 1)) & 0xFFFFFF for _ in range(n))
            for n in (3, 4)
            for _ in range(150)
        ]
        for codes in sets:
            for turn in T.DIRECTIONS[:1] if len(codes) == 2 else T.DIRECTIONS[1:2]:
                gradients.layer(turn, colours._stops([f"{code:06x}" for code in codes]))
        for codes in (*sets[:64:3], *sets[64::40]):
            for where in ("all", "messages"):
                fresh()
                assert use(T.write(None, {where: (codes, 90)})) in (S.HARD, S.TOO_HARD) or where in S.look(), codes
    finally:
        faulthandler.cancel_dump_traceback_later()


def test_drawn_later():
    """The look is saved but the palette can't be written: the click still answers, and QuickCSS tries again."""
    fresh(colours={"chat": "2a1f3d"})

    def full(*_a, **_k):
        raise OSError(28, "no space left")

    write, Q.write_atomic = Q.write_atomic, full
    try:
        assert use(OF_029).startswith("Theme applied") and S.look() == PARTS_029
        assert "@&main" not in Q.state["merged"]
    finally:
        Q.write_atomic = write
    Q.sync()
    assert "@&main" in Q.state["merged"] and "&main\t" in Q.PALETTE.read_text(encoding="utf-8")


def test_not_drawn_not_saved():
    fresh(colours={"chat": "2a1f3d"})
    was, drawn = settings_store.CONFIG.read_bytes(), Q.palette_text
    Q.palette_text = lambda _palette: 1 / 0
    try:
        assert use(OF_029) == S.CANNOT
    finally:
        Q.palette_text = drawn
    assert settings_store.CONFIG.read_bytes() == was


def test_the_users_css():
    """It counts, also when QuickCSS was off and never read it."""
    fresh()
    colours.switch_off()
    names = ("background-surface-higher", "background-base-lower", "background-base-lowest", "background-base-low")
    Q.CSS.write_text(":root { " + "".join(f"--{name}: #fff; " for name in names) + "}", encoding="utf-8")
    Q.state.update(mtime=None, colors={}, merged=None)
    assert use("oncord-theme all=#0b3038-#43206a text=#ffffff").startswith("Theme applied")  # it covers those
    undo()
    Q.state.update(mtime=None, colors={}, merged=None)
    assert use("oncord-theme messages=#101010 text=#ffffff faded=#eeeeee").startswith("Theme applied")
    assert colours.picked()["chat"] == "1a1a1e"  # brought along, over the white
    undo()
    Q.CSS.write_text(":root { --interactive-text-default: #1a1a1e }", encoding="utf-8")  # nothing goes over this one
    Q.state.update(mtime=None, colors={}, merged=None)
    assert use("oncord-theme chat=#101820") == S.TOO_HARD
    Q.CSS.write_text("", encoding="utf-8")
    fresh()


def test_odd_settings():
    """Changed by hand, or a disk that is full halfway."""
    for raw in (
        *(
            b"",
            b"{",
            b"[]",
            b'{"plugins": []}',
            b'{"plugins": [], "config": 5}',
            b'{"plugins": {"QuickCSS": true}, "config": []}',
        ),
        b'{"plugins": {"QuickCSS": true}, "config": {"QuickCSS": []}}',
    ):
        settings_store.CONFIG.write_bytes(raw)
        assert use(OF_029).startswith("Theme applied") and S.look() == PARTS_029, raw
        assert undo() == S.BACK and S.look() == {}, raw
    fresh()
    colours.switch_off()
    write, left = settings_store.write_atomic, [1]

    def once(*a, **k):
        if not left:
            raise OSError(28, "no space left")
        left.pop()
        return write(*a, **k)

    settings_store.write_atomic = once
    try:
        assert use(OF_029).startswith("Theme applied")  # one write is all it takes
    finally:
        settings_store.write_atomic = write
    assert plugin_loader.is_on("QuickCSS") and S.look() == PARTS_029 and "@&main" in Q.state["merged"]
    fresh()


def test_which_theme_discord_has():
    """Its number comes from the account, and each has its own."""
    kept = dict(clock._accounts)
    clock._accounts.clear()
    try:
        clock._yours("1")["theme"] = clock.LIGHT
        clock._yours("2")["theme"] = clock.DARK
        assert (clock.theme("1"), clock.theme("2"), clock.theme("3")) == (clock.LIGHT, clock.DARK, None)
    finally:
        clock._accounts.clear()
        clock._accounts.update(kept)
    for number, want in ((0, clock.DARKER), (1, 1), (4, 4), (5, None), (100, None)):
        clock.learn(base64.b64encode(bytes([clock.APPEARANCE << 3 | 2, 2, clock.THEME << 3, number])).decode())
        assert clock.theme() == want, number
    fresh(colours={"chat": "2a1f3d"})
    is_theme(None)
    assert S.copy() == S.COPIED and clipboard["text"] == "`oncord-theme chat=#2a1f3d`"
    assert use("oncord-theme dark text=#f3ecff").startswith(
        "Theme applied"
    )  # with the dark, as it could be a light one
    assert colours.picked()["chat"] == "323339"
    assert use(OF_029).startswith("Theme applied")


def test_in_a_message():
    fresh(colours={"chat": "2a1f3d"})
    me = {"author": {"id": "1"}, "channel_id": "5"}
    clicked = []
    menus.api_hooks["notify"] = lambda text, *a, **k: clicked.append(text)

    def shown():
        return {action for _p, action, menu, mid in menus.menu_when_lines() if menu == "message" and mid == "77"}

    def click(action):
        menus.menu_click("message", S.MENU, action, "5", "77", wait=True)

    S.start()
    S.on_answer([{"id": "77", "content": f"mine: {OF_029}", **me}, {"id": "78", "content": "hi", **me}])
    assert shown() == {"use-theme"} and list(S._found) == ["77"] and S.look() == {"chat": ((0x2A1F3D,), None)}
    click("use-theme")
    assert S.look() == PARTS_029 and shown() == {"use-theme", "undo-theme"}
    later()
    click("undo-theme")
    assert colours.picked() == {"chat": "2a1f3d"} and shown() == {"use-theme"}
    S.on_dispatch("MESSAGE_UPDATE", {"id": "77", "channel_id": "5"})  # an embed came
    S.on_dispatch("MESSAGE_UPDATE", {"id": "77", "content": f"mine: {OF_029}", **me})
    assert shown() == {"use-theme"} and not S._found["77"][1]
    # edited while the menu was open: not what the user saw
    S.on_dispatch("MESSAGE_UPDATE", {"id": "77", "content": "oncord-theme chat=#101820", **me})
    for _ in range(2):
        click("use-theme")
        assert colours.picked() == {"chat": "2a1f3d"}
    later()
    click("use-theme")
    assert colours.picked()["chat"] == "101820"
    S.on_dispatch("MESSAGE_UPDATE", {"id": "77", "content": "gone", **me})
    assert not shown()
    S.on_answer([{"id": "77", "content": "oncord-theme chat=#201820", **me}])  # and back, seen in a list
    click("use-theme")
    assert shown() and colours.picked()["chat"] == "101820"
    # edited once more at the moment of the second click: what was asked about is used, and the newer one asks again
    later()
    yes = S._said_yes

    def edited(about):
        if about[0] == "77":
            threading.Thread(
                target=S.on_dispatch, args=("MESSAGE_UPDATE", {"id": "77", "content": OF_029, **me})
            ).start()
            time.sleep(0.05)
        return yes(about)

    S._said_yes = edited
    click("use-theme")
    S._said_yes = yes
    for _ in range(100):
        if S._found["77"] == ((1, PARTS_029), True):
            break
        time.sleep(0.01)
    assert S._found["77"] == ((1, PARTS_029), True) and colours.picked()["chat"] == "201820"
    click("use-theme")
    assert colours.picked()["chat"] == "201820"
    S.on_dispatch("MESSAGE_UPDATE", {"id": "77", "content": "gone", **me})
    was = settings_store.CONFIG.read_bytes()
    click("use-theme")
    S.on_dispatch("MESSAGE_CREATE", {"id": "77", "content": "oncord-theme dark see=3", **me})
    assert not shown()
    for odd in (None, 5, ["x"], {"a": 1}):
        S.on_dispatch("MESSAGE_CREATE", {"id": "9", "content": odd, **me})
    S.on_dispatch("MESSAGE_CREATE", None)
    for n in range(S.KEEP + 50):
        S.on_dispatch("MESSAGE_CREATE", {"id": str(1000 + n), "content": OF_029, "webhook_id": "3", **me})
    assert len(S._found) == S.KEEP and settings_store.CONFIG.read_bytes() == was  # nothing without a click


def test_buttons():
    fresh(colours={"chat": "2a1f3d"})
    said.clear()
    names = ("copy_theme", "paste_theme", "undo_theme")
    for n, name in enumerate(names):
        settings_page.page_action(name)
        while len(said) <= n:
            time.sleep(0.01)
    assert said == [S.COPIED, S.SAME, S.NO_UNDO], said
    assert f"%~share\tstatus\ttext\t{S.NO_UNDO}" in oncord_native.STATE.read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ok")
