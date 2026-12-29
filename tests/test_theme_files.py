# SPDX-License-Identifier: GPL-3.0-or-later
"""Hostile theme files and quickcss.css: each is read in a process of its own, with a limit on time and memory. And the
way back: "no-themes", also made by oncord after it stopped in the middle of a theme."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from helpers import remove, temp_xdg

GOOD = "--text-muted: #040506;"


def _late(levels):
    """Each variable is eleven times the one before, and only turns into a var() after some rounds."""
    use = "var(--z," * 9 + "v" + ")" * 9 + "ar(--b{})"
    return "--b0:" + "x " * 400 + ";" + "".join(f"--b{i}:{use.format(i - 1) * 11};" for i in range(1, levels))


HOSTILE = {
    "gradient": "--oncord-gradient: linear-gradient(#00007f, #000080);",
    "glued comments": GOOD + "//**/* " * 140_000,
    "open comments": GOOD + "/* " * 340_000,
    "spaces": GOOD + "".join(f"--a{i}: var(--q," + " " * 99 + "x " * 440 + ";" for i in range(1000)),
    "only spaces": GOOD + "".join(f"--a{i}: var(--q," + " " * 980 + ";" for i in range(300)),
    "late": GOOD + _late(9),
    "dashes": GOOD + "-" * 1_000_000,
    "names": GOOD + "--a " * 250_000,
    "digits": GOOD + "".join(f"--a{i}: rgb(" + "1" * 970 + "x 1 1);" for i in range(1000)),
    "huge number": GOOD + "--x: rgb(1e999 0 0);",
    "chain": GOOD + "".join(f"--v{i}: var(--v{i + 1});" for i in range(20_000)),
    "circle": GOOD + "--a: x var(--b); --b: y var(--a);",
    "many": GOOD + "--a:#123;" * 110_000,
    "brackets": GOOD + "--a: " + "(" * 500_000,
}
SECONDS = 20  # for a slow machine that does other things, too. Each takes well under one


def child(kind, folder):
    """In the process of its own."""
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3,) * 2)
    os.environ["XDG_CONFIG_HOME"] = os.environ["XDG_DATA_HOME"] = os.environ["ONCORD_DATA_DIR"] = folder
    os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
    sys.path.insert(0, str(ROOT / "core"))
    import oncord  # noqa: F401
    import oncord_api
    import plugin_loader
    import settings_store
    import themes

    css, Q = HOSTILE[kind], plugin_loader.find("QuickCSS")
    assert str(Q.CSS).startswith(folder)
    began = time.process_time()
    (themes.folder() / "a.css").write_text(css, encoding="utf-8")
    themes.listing()
    themes.set_on("a.css", True)
    [(_name, _title, text, on)] = themes.listing()
    theme = themes.colours()
    themes.set_on("a.css", False)
    oncord_api.palette_layers.pop(themes.LAYER, None)
    settings_store.edit_settings(lambda data: data.update(plugins={"QuickCSS": True}))
    Q.CSS.write_text(css, encoding="utf-8")
    Q.sync()
    palette = Q.PALETTE.read_text(encoding="utf-8")
    print(json.dumps([text, on, len(theme), palette.count("\n"), time.process_time() - began]))


def test_hostile_files():
    for kind in HOSTILE:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            try:
                r = subprocess.run(
                    [sys.executable, __file__, "child", kind, folder], capture_output=True, text=True, timeout=SECONDS
                )
            except subprocess.TimeoutExpired:
                raise AssertionError(f"{kind}: oncord hangs") from None
        assert r.returncode == 0, (kind, r.stderr[-1500:])
        text, on, theme, palette, took = json.loads(r.stdout.splitlines()[-1])
        assert (text, on) == ("", True) and theme and palette, (kind, text, theme, palette)
        assert took < 8, (kind, took)


temp_xdg("CONFIG")
os.environ["ONCORD_DATA_DIR"] = str(temp_xdg("DATA"))
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(ROOT / "core"))
if sys.argv[1:2] != ["child"]:
    import colours
    import theme_files

    import oncord  # noqa: F401
    import oncord_api
    import paths
    import plugin_loader
    import settings_page
    import settings_store
    import themes

    Q = plugin_loader.find("QuickCSS")
    HERE = paths.config_dir()


def palette():
    Q.sync()
    return dict(line.split("\t") for line in Q.PALETTE.read_text(encoding="utf-8").splitlines())


def test_picked_gradient():
    """The same colours, picked on the Themes page."""
    drawn = {"set": "", "angle": 135, "colours": ["00007f", "000080"]}
    made = theme_files.in_time(colours.tokens, {}, lambda part=None: None if part else drawn)
    shared = {made[t] for t in ("background-base-lower", "background-base-lowest", "background-base-low")}
    assert len(shared) == 3, "the parts need colours of their own"


def test_not_a_file():
    """A pipe or a device, also in the place of quickcss.css, isn't waited for."""
    if os.name == "nt":
        return
    settings_store.edit_settings(lambda data: data.update(plugins={"QuickCSS": True}))
    made = [HERE / "themes" / "pipe.css", HERE / "themes" / "zero.css", Q.CSS]
    themes.folder()
    os.mkfifo(made[0])
    os.symlink("/dev/zero", made[1])
    remove(Q.CSS, missing_ok=True)
    os.mkfifo(Q.CSS)

    def look():
        for name in ("pipe.css", "zero.css"):
            assert themes._colours_of(name) == (themes.UNREADABLE, {})
        assert themes.listing() == [] and palette() == {}

    try:
        theme_files.in_time(look)
    finally:
        for path in made:
            path.unlink()


def test_too_big():
    settings_store.edit_settings(lambda data: data.update(plugins={"QuickCSS": True}))
    remove(Q.CSS, missing_ok=True)
    with open(Q.CSS, "wb") as f:
        f.write(b"--text-normal: red;")
        f.truncate(2**30)  # takes no space
    said, real = [], oncord_api.notify
    oncord_api.notify = said.append
    try:
        assert palette() == {} and palette() == {}
    finally:
        oncord_api.notify = real
    assert said == ["quickcss.css is over 4 MB, so it isn't used"], said
    Q.CSS.write_text("--text-normal: red; --x: " + "A" * 2_000_000, encoding="utf-8")
    assert palette() == {"text-default": "ff0000ff"}, "one with a picture in it works"


def test_saved_twice():
    """Windows counts file times in steps: the second save can have the first one's time, and the same size."""
    settings_store.edit_settings(lambda data: data.update(plugins={"QuickCSS": True}))
    now = time.time_ns()
    for colour, want in (("red;", "ff0000ff"), ("tan;", "d2b48cff"), ("blue", "0000ffff")):
        Q.CSS.write_text(f"--text-normal: {colour}", encoding="utf-8")
        os.utime(Q.CSS, ns=(now, now))
        assert palette() == {"text-default": want}, colour
    reads, real = [], theme_files.read
    theme_files.read = lambda *args: reads.append(args) or real(*args)
    try:
        os.utime(Q.CSS, ns=(now - 10**10,) * 2)
        for _ in range(3):
            palette()
        assert len(reads) == 1, "it's read again without a change"
    finally:
        theme_files.read = real


def test_time_limit():
    """For the next fault that nobody knows yet."""

    def forever():
        while True:
            pass

    theme_files.SECONDS, before = 0.3, theme_files.SECONDS
    kept, themes._colours = themes._colours, lambda css: forever()
    (themes.folder() / "slow.css").write_text(GOOD, encoding="utf-8")
    began = time.monotonic()
    try:
        themes.set_on("slow.css", True)
        for _ in range(20):  # it isn't tried again each time
            assert themes.colours() == {}
        assert themes.listing()[0][2] == themes.TOO_SLOW
        assert time.monotonic() - began < 5 and not (HERE / theme_files.MARK).exists()
    finally:
        themes._colours, theme_files.SECONDS = kept, before
        themes.set_on("slow.css", False)
        remove(themes.folder() / "slow.css")


def test_busy_pc():
    """The PC did something else all that time: that isn't the theme's fault."""
    theme_files.SECONDS, before = 0.3, theme_files.SECONDS
    waits = [0.8, 0.8, 0]
    try:
        assert theme_files.in_time(lambda: time.sleep(waits.pop(0)) or "read") == "read" and not waits
    finally:
        theme_files.SECONDS = before


def test_off_is_not_read():
    """Nor is anything read for the page, which Discord's start waits for."""
    kept, themes._colours = themes._colours, lambda css: 1 / 0
    try:
        (themes.folder() / "a.css").write_text("/** @name A */" + GOOD, encoding="utf-8")
        settings_store.edit_settings(lambda data: data.update(themes=["a.css"]))
        assert themes.listing() == [("a.css", "A", "", True)]
    finally:
        themes._colours = kept
        themes._read.clear()


def test_in_use():
    """Windows: another program has the file open for a moment."""
    (themes.folder() / "a.css").write_text(GOOD, encoding="utf-8")
    real, theme_files.read = theme_files.read, lambda path, most: open(path / "x")
    try:
        assert themes._colours_of("a.css") == (themes.UNREADABLE, {})
    finally:
        theme_files.read = real
    assert themes._colours_of("a.css")[1], "it isn't tried again"


def test_way_back():
    (themes.folder() / "a.css").write_text(GOOD, encoding="utf-8")
    Q.CSS.write_text("--text-normal: red;", encoding="utf-8")
    settings_store.edit_settings(lambda data: data.update(themes=["a.css"], plugins={"QuickCSS": True}))
    oncord_api.palette_layers[themes.LAYER] = themes.colours
    assert set(palette()) == {"text-default", "text-muted"} and theme_files.at_start() is None
    before = settings_store.read_settings()
    for name in theme_files.OFF:
        (HERE / name).mkdir()
        assert palette() == {} and themes.colours() == {} and not themes.listing()[0][3]
        assert theme_files.at_start() == theme_files.SWITCHED_OFF
        (HERE / name).rmdir()
        assert len(palette()) == 2 and settings_store.read_settings() == before, "it comes back as it was"

    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    mark = HERE / theme_files.MARK
    mark.write_text(f"{os.getpid()}\n")  # this proxy is reading one just now
    assert theme_files.at_start() is None and mark.exists()
    for left in (f"{ended.pid}\n", ""):
        mark.write_text(left)
        assert theme_files.at_start() == theme_files.STOPPED and not mark.exists()
        assert palette() == {} and theme_files.at_start() == theme_files.SWITCHED_OFF
        assert themes.set_on("a.css", True)  # a click on the page
        assert not theme_files.paused() and len(palette()) == 2
    # any of these is a wish for colours, too. The themes stay off, as one can be the reason
    for click in (
        lambda: settings_page.set_page_value(settings_page.COLOURS, "chat", "112233"),
        lambda: settings_page.page_action("open_css"),
    ):
        settings_page.edit_text = lambda path: None
        settings_store.edit_settings(lambda data: data.update(themes=["a.css"]))
        (HERE / "no-themes").write_text("")
        click()
        assert not theme_files.paused() and themes.enabled() == [] and palette()["text-default"] == "ff0000ff"
    oncord_api.palette_layers.pop(themes.LAYER)


def test_shown_names():
    marks = "\u202e\u200b\u2066\ufeff\u00ad\u061c"
    header = f"/** @name {marks}Ni{marks}ght\n@description a{marks}b */"
    (themes.folder() / f"b{marks}.css").write_text(header, encoding="utf-8")
    (themes.folder() / "\u200b.css").write_text("")
    shown = {name: (title, text) for name, title, text, _on in themes.listing()}
    assert shown[f"b{marks}.css"] == ("Night", "ab") and shown["\u200b.css"] == ("Theme", "")


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child(*sys.argv[2:])
        sys.exit()
    test_hostile_files()
    test_picked_gradient()
    test_not_a_file()
    test_too_big()
    test_saved_twice()
    test_time_limit()
    test_busy_pc()
    test_off_is_not_read()
    test_in_use()
    test_way_back()
    test_shown_names()
    print("theme files ok")
