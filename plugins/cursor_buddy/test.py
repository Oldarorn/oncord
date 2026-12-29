# SPDX-License-Identifier: GPL-3.0-or-later
"""CursorBuddy: choosing, showing and removing a picture, the settings native.c reads, and only one figure when Oneko
is on too."""

import io
import os
import pathlib
import re
import sys
import tempfile
import threading

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
from mitmproxy.test import tutils
from native_c import NATIVE, ROOT, function, run, struct

from parity_common import P, notes, set_setting, turn_on

import file_picker

NAME = "CursorBuddy"
cb = P[NAME]
cb.FOLDER = pathlib.Path(tempfile.mkdtemp()) / "cursor-buddy"
WORK = pathlib.Path(tempfile.mkdtemp())
picked = []
file_picker.pick = lambda *_a, **_k: picked.pop()  # never a window on screen


def click(button):
    notes.clear()
    set_setting(NAME, "picture", button)
    for t in threading.enumerate():
        if t.name == "oncord-buddy":
            t.join(30)
    return list(notes)


def file(name, frames, **more):
    path = WORK / name
    extra = {"save_all": True, "append_images": frames[1:], "duration": 50} if len(frames) > 1 else {}
    frames[0].save(path, **extra, **more)
    return path


def asked(address):
    return cb.on_cdn(tutils.treq(host="cdn.discordapp.com", path=address))


def names():
    return [label for _v, label in cb.figures()]


def test_odd_pictures():
    """A later frame bigger than the first, one that stays for a minute, and an old picture that is left over."""
    turn_on(NAME)
    small = file("small.gif", [Image.new("L", (10, 10), c) for c in (0, 255)]).read_bytes()
    at = small.rindex(b"\x2c\x00\x00\x00\x00")  # where the last frame's size stands
    big = small[: at + 5] + (9000).to_bytes(2, "little") * 2 + small[at + 9 :]
    (WORK / "bomb.gif").write_bytes(big)
    picked.append([WORK / "bomb.gif"])
    assert click("choose") == [cb.TOO_BIG]
    slow = [Image.new("RGBA", (20, 20), c) for c in ("red", "lime", "blue")]
    slow[0].save(WORK / "slow.png", save_all=True, append_images=slow[1:], duration=65535)
    picked.append([WORK / "slow.png"])
    assert click("choose") == ["Your picture is ready"]
    chosen = cb.SETTINGS.store.figure
    old = cb.FOLDER / ("0" * 16 + ".webp")
    old.write_bytes(b"x")
    os.utime(old, (1, 1))
    assert cb.SETTINGS.store.figure == chosen and cb.figures()[-1][0] == chosen
    old.unlink()
    click("remove")
    assert cb.SETTINGS.store.figure == "white"


def test_see_through():
    """GIFs of few colours, which libwebp takes for solid ones."""
    for side in (16, 32, 64):
        frames = [Image.new("RGBA", (side, side)) for _ in range(3)]
        for i, frame in enumerate(frames):
            frame.paste((200, 60, 0, 255), (4 + i, 4, 12 + i, 14))
        path = file("few.gif", frames, disposal=2)
        with Image.open(io.BytesIO(cb.convert(path.read_bytes()))) as im:
            assert im.n_frames == 3 and im.mode == "RGBA", (side, im.mode)
            for n in range(3):
                im.seek(n)
                assert im.convert("RGBA").getpixel((0, 0))[3] == 0, (side, n)


def test_picture():
    turn_on(NAME)
    assert names() == ["White cat", "Black cat", "Orange cat", "Grey cat"]
    assert [v for v, _ in cb.buttons()] == ["choose"] and cb.SETTINGS.store.figure == "white"

    picked.append([file("wide.png", [Image.new("RGBA", (300, 100), (255, 0, 0, 255))])])
    assert click("choose") == ["Your picture is ready"]
    first = cb.SETTINGS.store.figure
    assert re.fullmatch(r"own-[0-9a-f]{16}", first) and names()[-1] == "Your picture"
    res = asked(f"/oncord/cursor-buddy/{first[4:]}.webp")
    assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
    with Image.open(io.BytesIO(res.content)) as im:
        im = im.convert("RGBA")
        assert im.size == (cb.SIDE, cb.SIDE)
        assert im.getpixel((96, 96)) == (255, 0, 0, 255) and im.getpixel((96, 5))[3] == 0  # not stretched

    gif = [Image.new("RGB", (40, 40), c) for c in ("red", "lime", "blue")]
    picked.append([file("moves.gif", gif)])
    click("choose")
    second = cb.SETTINGS.store.figure
    assert second != first and len(list(cb.FOLDER.iterdir())) == 1  # only the newest is kept
    assert asked(f"/oncord/cursor-buddy/{first[4:]}.webp").status_code == 404
    with Image.open(cb.FOLDER / f"{second[4:]}.webp") as im:
        assert im.n_frames == 3

    for bad, says in (
        (file("photo.png", [Image.new("RGB", (9, 9))], format="JPEG"), cb.NOT_ONE),
        (file("huge.png", [Image.new("1", (cb.MOST_PIXELS + 1, 1))]), cb.TOO_BIG),
    ):
        picked.append([bad])
        assert click("choose") == [says] and cb.SETTINGS.store.figure == second
    heavy = WORK / "heavy.gif"
    heavy.write_bytes(b"GIF89a" + bytes(cb.MOST_BYTES))
    picked.append([heavy])
    assert click("choose") == [cb.TOO_BIG]
    picked.append([])
    assert click("choose") == []
    picked.append(None)
    assert click("choose") == [cb.NO_WINDOW] and cb.SETTINGS.store.figure == second

    click("remove")
    assert cb.SETTINGS.store.figure == "white" and "Your picture" not in names() and not list(cb.FOLDER.iterdir())
    for other in ("/oncord/cursor-buddy/../../settings.json", "/oncord/cursor-buddy/x.webp", "/avatars/1/a.png"):
        assert asked(other) is None


def test_looks():
    src = (ROOT / "plugins" / "cursor_buddy" / "native.c").read_text(encoding="utf-8")
    shared = (NATIVE / "follower.h").read_text(encoding="utf-8")
    coats = re.search(r"enum \{\s*ONK_WHITE,.*?\};", shared, re.S).group(0)
    options = {k: [v for v, _ in cb.SETTINGS.options(cb.SETTINGS.defs[k])] for k in ("figure", "size", "speed")}
    calls = "".join(
        f'show("{f}", "{options["size"][i]}", "{options["speed"][i]}");' for i, f in enumerate(options["figure"])
    )
    code = f"""
    #include <stdio.h>
    #include <stddef.h>
    #include <string.h>
    {coats}
    {struct(shared, "onk_look")}
    {re.search(r"^static .*onk_usual = .*$", shared, re.M).group(0)}
    static struct onk_look onk_l;
    static struct {{ int placed; }} onk;
    {function(src, "buddy_look")}
    typedef int (*onk_look_fn)(struct onk_look *l);
    static onk_look_fn onk_looks[2];
    {function(shared, "onk_on")}
    static int buddy_is_on, oneko_is_on;
    static int buddy(struct onk_look *l) {{
        if (buddy_is_on) buddy_look(l, "black", "huge", NULL);
        return buddy_is_on;
    }}
    static int oneko(struct onk_look *l) {{ (void)l; return oneko_is_on; }}
    static void show(const char *f, const char *size, const char *speed) {{
        struct onk_look l = onk_usual;
        buddy_look(&l, f, size, speed);
        printf("%d %.0f %.0f %d\\n", l.coat, l.px, l.stride, l.step_ms);
    }}
    int main(void) {{
        {calls}
        show("own-1234", NULL, "?");
        onk_looks[0] = buddy, onk_looks[1] = oneko;
        for (int i = 0; i < 4; i++) {{
            buddy_is_on = i & 1, oneko_is_on = i >> 1, onk.placed = 1;
            int on = onk_on();
            printf("%d %d %.0f %d\\n", on, onk_l.coat, onk_l.px, onk.placed);
        }}
        return 0;
    }}
    """
    out = run(code)
    if out is None:
        return
    lines = out.splitlines()
    assert lines[:5] == ["0 1 5 100", "1 2 7 80", "2 3 11 60", "3 4 16 40", "0 2 7 80"], out
    # off, only the buddy, only Oneko as it always looked, both: the buddy
    assert [x.split()[0] for x in lines[5:]] == ["0", "1", "1", "1"], out
    assert lines[6:] == ["1 1 4 0", "1 0 2 0", "1 1 4 0"], out


if __name__ == "__main__":
    test_picture()
    test_odd_pictures()
    test_see_through()
    test_looks()
    print("CursorBuddy ok")
