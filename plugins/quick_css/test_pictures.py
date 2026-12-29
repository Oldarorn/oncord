# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's own picture: reading and keeping it, the Themes page's clicks, and where the native side paints it."""

import io
import os
import pathlib
import sys
import tempfile
import threading

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from native_c import function, run

tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["XDG_CONFIG_HOME"] = os.environ["ONCORD_DATA_DIR"] = tmp.name
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(ROOT / "core"))
import backgrounds
import colours
from mitmproxy import http

import file_picker
import oncord  # noqa: F401
import plugin_loader

HERE = pathlib.Path(__file__).parent
Q = plugin_loader.find("QuickCSS")


def picture(size, kind="PNG", mode="RGB", colour="red", **more):
    out = io.BytesIO()
    Image.new(mode, size, colour).save(out, kind, **more)
    return out.getvalue()


def refused(data):
    try:
        backgrounds.convert(data)
    except backgrounds.Refused as why:
        return str(why)
    raise AssertionError("it was taken")


def test_two_at_once():
    """Two windows to pick a file that close together: both pictures stay."""
    real, both = backgrounds.pictures, threading.Barrier(2)

    def slow():
        now = real()
        try:
            both.wait(0.2)
        except threading.BrokenBarrierError:
            pass
        return now

    backgrounds.pictures = slow
    try:
        each = [
            threading.Thread(target=backgrounds.keep, args=(where, picture((8, 8), colour=colour), (8, 8)))
            for where, colour in (("window", "red"), ("members", "blue"))
        ]
        for t in each:
            t.start()
        for t in each:
            t.join()
    finally:
        backgrounds.pictures = real
    assert backgrounds.pictures().keys() == {"window", "members"}
    for where in ("window", "members"):
        backgrounds.remove(where)


def test_convert():
    for size, kept in (
        ((300, 200), (300, 200)),
        ((5120, 3200), (2560, 1600)),
        ((5120, 1600), (5000, 1562)),
        ((2000, 6000), (1667, 5000)),
        ((12000, 3000), (5000, 1250)),
        ((1, 12000), (1, 5000)),
    ):
        data, got = backgrounds.convert(picture(size))
        with Image.open(io.BytesIO(data)) as im:
            assert im.format == "WEBP" and im.size == got, (size, got)
        assert max(got) <= backgrounds.MOST_KEPT and got == kept, (size, got)
    # 16-bit grey stays grey
    for value in (0, 30000, 65535):
        with Image.open(io.BytesIO(backgrounds.convert(picture((40, 30), mode="I;16", colour=value))[0])) as im:
            assert all(abs(n - value / 257) <= 3 for n in im.convert("RGB").getpixel((20, 15))), value
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "a camera"  # on its side
    data, size = backgrounds.convert(picture((400, 200), "JPEG", exif=exif))
    assert size == (200, 400) and b"a camera" not in data
    with Image.open(io.BytesIO(backgrounds.convert(picture((9, 9), mode="RGBA", colour=(1, 2, 3, 0)))[0])) as im:
        assert im.convert("RGBA").getpixel((4, 4))[3] == 0
    assert refused(b"no picture") == refused(picture((9, 9))[:40]) == refused(b"") == backgrounds.NOT_ONE
    assert refused(picture((9, 9), "GIF")) == backgrounds.NOT_ONE
    assert refused(picture((12001, 2))) == refused(picture((9000, 9000), mode="1", colour=0)) == backgrounds.TOO_BIG
    assert refused(b"x" * (backgrounds.MOST_BYTES + 1)) == backgrounds.TOO_BIG


def rows():
    return {row[1]: row for row in colours.rows("x")}


def palette():
    Q.sync()
    return Q.PALETTE.read_text(encoding="utf-8")


def ask(path):
    return Q.on_cdn(http.Request.make("GET", "https://cdn.discordapp.com" + path))


def test_page():
    said = []
    backgrounds.notify = said.append
    assert [b[0] for b in rows()["picture"][6]] == ["choose"] and "strength" not in rows()
    file = pathlib.Path(tmp.name) / "mine.PNG"
    file.write_bytes(picture((640, 400)))
    file_picker.pick = lambda *_a, **_more: [file]
    backgrounds.choose("window")
    assert plugin_loader.is_on("QuickCSS") and not said
    (kept,) = backgrounds.folder().glob("*")
    assert palette() == f"%window\t{kept.stem} 640 400 {backgrounds.USUAL}\n"
    assert rows()["picture"][6][1] == ("remove", "Remove") and rows()["strength"][3] == str(backgrounds.USUAL)
    assert rows()["on"][3] is True

    res = ask(f"/oncord/background/{kept.name}?size=64")
    assert res.status_code == 200 and res.content == kept.read_bytes() and res.headers["content-type"] == "image/webp"
    assert ask("/oncord/background/0123456789abcdef.webp").status_code == 404
    assert ask("/oncord/background/../../settings.json") is None and ask("/avatars/1/2.webp") is None

    colours.change("strength", "60")
    assert palette().endswith(" 60\n")
    for bad in ("0", "61", "-5", "x", ""):
        try:
            colours.change("strength", bad)
        except ValueError:
            continue
        raise AssertionError(bad)

    # another picture keeps the strength, and the old file goes
    file.write_bytes(picture((50, 40), colour="blue"))
    backgrounds.choose("window")
    (second,) = backgrounds.folder().glob("*")
    assert second != kept and palette() == f"%window\t{second.stem} 50 40 60\n"

    file.write_bytes(b"broken")
    backgrounds.choose("window")
    assert said == [backgrounds.NOT_ONE] and second.is_file()
    file_picker.pick = lambda *_a, **_more: None
    backgrounds.choose("window")
    assert said[1:] == [backgrounds.NO_WINDOW]

    # switched off, or without its file, Discord looks as usual
    colours.change("on", "0")
    assert palette() == "" and "strength" not in rows()
    colours.change("on", "1")
    second.rename(second.with_suffix(".away"))
    assert palette() == "" and [b[0] for b in rows()["picture"][6]] == ["choose"]
    second.with_suffix(".away").rename(second)
    assert palette()
    for bad in ({"window": {"file": "../../x", "size": [1, 1], "strength": 25}}, {"window": 5}, [], "x",
                {"window": {"file": second.stem, "size": [0, 1], "strength": 25}}):  # fmt: skip
        colours.save(bad, backgrounds.KEY)
        assert palette() == "", bad
    colours.save({"window": {"file": second.stem, "size": [50, 40], "strength": 25}}, backgrounds.KEY)
    assert palette()
    colours.change("picture", "remove")
    assert palette() == "" and not list(backgrounds.folder().glob("*"))


def test_one_part():
    file = pathlib.Path(tmp.name) / "part.png"
    file.write_bytes(picture((64, 32), colour="green"))
    file_picker.pick = lambda *_a, **_more: [file]
    assert "members:strength" not in rows() and [b[0] for b in rows()["members:picture"][6]] == ["choose"]
    for bad in (("members:strength", "50"), ("nope:picture", "remove"), (":picture", "remove")):
        try:
            colours.change(*bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    backgrounds.choose("messages")
    (green,) = backgrounds.folder().glob("*")
    assert palette() == f"%main\t{green.stem} 64 32 25\n%header\t{green.stem} 64 32 25\n"
    assert rows()["messages:strength"][4] == "Strength" and "messages:reset" in rows() and "strength" not in rows()

    # the window's picture shows on every part, on each as much as the user wants
    file.write_bytes(picture((64, 40)))
    backgrounds.choose("window")
    assert rows()["members:strength"][3:5] == ("25", "See-through")
    colours.change("members:strength", "0")
    colours.change("messages:strength", "80")
    window = backgrounds.pictures()["window"]["file"]
    assert palette().splitlines() == [
        f"%window\t{window} 64 40 25", f"%main\t{green.stem} 64 32 80", f"%header\t{green.stem} 64 32 80", "%members\t- 0 0 0",
    ]  # fmt: skip
    # the same file twice, and it stays until nobody has it
    backgrounds.choose("members")
    colours.change("picture", "remove")
    assert palette().count(window) == 1 and len(list(backgrounds.folder().glob("*"))) == 2
    assert rows()["members:strength"][3] == "25"
    colours.change("members:reset", "all")
    colours.change("messages:picture", "remove")
    assert palette() == "" and not list(backgrounds.folder().glob("*"))


PICTURE = (HERE / "native.picture.c").read_text(encoding="utf-8")
GRADIENT = (HERE / "native.gradient.c").read_text(encoding="utf-8")
for name in ("follower", "paint_image"):
    include = f'#include "../../preload/native/{name}.h"\n'
    assert include in PICTURE
    PICTURE = PICTURE.replace(include, "")
HOOK = (ROOT / "preload" / "native" / "paint_image.h").read_text(encoding="utf-8")
CODE = (
    r"""
#include <assert.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define COUNT(a) (sizeof(a) / sizeof *(a))
#define LOG(...) ((void)0)
static float zoom = 1;
#define ZOOMED(v) ((v) * zoom)
#define NATIVE_AT(b, i) ((void *)push)
#define NATIVE_LINUX 1
#define WINDOW_SIZE 0
#define WINDOW_OPACITY 0x794
#define HAVE_PAINT_IMAGE_START
static const uint8_t PAINT_IMAGE_START[16];
enum { PAINT_IMAGE, ONK_OVERLAYS, ONK_CHILDREN_PUSH, ONK_DIV_CHILDREN = 0 };
struct native_build { int none; };
struct ov_vec { size_t len; };
typedef void (*ov_list_cb)(struct ov_vec *, void *, void **);
typedef void (*onk_push_fn)(void *, void *);
typedef uint8_t onk_buf[0x400] __attribute__((aligned(16)));
static struct native_build one, *onk_b = &one;
static int onk_pictures = 1, nitro_on = 1, shows, asked;
static long long now = 1;
static long long oncord_now_ms(void) { return now; }
static ov_list_cb list_cb;
static int ov_on_list(struct native_build *b, int i, ov_list_cb cb) { (void)b, (void)i; list_cb = cb; return 0; }
static float placed, places[20];   // the last square's left edge, and all since overlay()
static int nplaces;
static uint8_t *onk_div(uint8_t *d) { return d; }
static void onk_any(uint8_t *any, uint8_t *div) { (void)any, (void)div; }
static int onk_vec_front(struct ov_vec *v, const void *any) { (void)any; v->len++; return 1; }
static void onk_place(uint8_t *s, float x, float y, float w, float h, int b, const void *bg) { (void)s, (void)y, (void)b, (void)bg; assert(w == h); placed = places[nplaces++] = x; }
static void onk_no_clicks(uint32_t b) { (void)b; }
static int nh_element(void *out, const char *id, void *node, void (*click)(uint32_t)) { (void)out, (void)id, (void)click; return !node; }
static void push(void *a, void *b) { (void)a, (void)b; }
static const char *address;
static void *view_picture(const char *a, float side, int moves) { (void)side, (void)moves; address = a; asked++; return &one; }
typedef void (*rd_tick_fn)(void);
static rd_tick_fn later;
static int rd_after(int ms, rd_tick_fn fn) { (void)ms; later = fn; return 0; }
static const char *keep(const char *s) {
    static char *all[20];
    int i = 0;
    while (all[i] && strcmp(all[i], s)) i++;
    return all[i] ? all[i] : (all[i] = strdup(s));
}
static int64_t arcs[4] = {1, 1, 1, 1};
static int painted;
static float at_got[4], clip_got[4], seen_got;
static uint8_t *window;
static void *phoenix(uint8_t *w, const float *clip, const float *b, const float *r, int64_t *image, size_t frame, uint32_t grey) {
    assert(w == window && !frame && !grey && *image > 0);
    memcpy(at_got, b, sizeof at_got);
    memcpy(clip_got, clip, sizeof clip_got);
    memcpy(&seen_got, w + WINDOW_OPACITY, 4);
    (void)r;
    painted++;
    --*image;
    return NULL;
}
#define fits(b, i) 1
#define hook_at(fn, usual, with) ((void)(usual), (void)(with), (void *)phoenix)
"""
    + (ROOT / "preload" / "native" / "quad.h").read_text(encoding="utf-8")
    + HOOK
    + "\n".join(function(GRADIENT, name) for name in ("gr_abs", "gr_min", "gr_max"))
    + "\nenum { REGION_RAIL, REGION_SIDEBAR, REGION_MEMBERS, REGIONS };\n"
    + 'static const char *const PART_NAMES[REGIONS] = {"rail", "sidebar", "members"};'
    + "\n"
    + PICTURE
    + r"""
static void palette_show(void) { shows++; }
static void load_part(const char *line, const char *part, const char *its) {
    pictures_clear();
    if (line) pictures_read("window", 6, line);
    if (its) pictures_read(part, strlen(part), its);
    pictures_done();
}
static void load(const char *line) { load_part(line, "", NULL); }
static size_t overlay(void) {
    struct ov_vec v = {0};
    nplaces = 0;
    list_cb(&v, window, NULL);
    return v.len;
}
// Phoenix has loaded a picture of this shape and paints it so that it covers its square
static void painted_at(float left, float ratio, int64_t *arc) {
    float side = 64 * zoom, w = ratio > 1 ? side * ratio : side, h = ratio > 1 ? side : side / ratio;
    float b[4] = {left + (side - w) / 2, (side - h) / 2, w, h};
    ++*arc;
    pi_hook(window, b, b, b, arc, 0, 0);
}
static void there(int64_t *arc) { painted_at(placed, 1, arc); }
int main(void) {
    static uint8_t mem[0x800];
    window = mem;
    float one_ = 1, full[4] = {0, 0, 1600, 1000};
    memcpy(mem + WINDOW_OPACITY, &one_, 4);
    install_pictures();
    assert(pictures_can && pi_take);

    // without a picture nothing is asked for, and lines that aren't right are no picture
    static const char *const bad[] = {NULL, "", "0123456789abcdef", "0123456789abcdef 10 10", "0123456789abcde 10 10 25",
        "0123456789abcdeX 10 10 25", "0123456789abcdef 0 10 25", "0123456789abcdef 10 10 0", "0123456789abcdef 10 10 101"};
    for (size_t i = 0; i < COUNT(bad); i++) {
        load(bad[i]);
        assert(!overlay() && !backdrop_shows(0) && !asked);
    }
    // it's asked for until it comes, not for good
    load("0123456789abcdef 800 1000 25");
    assert(overlay() == 1 && !backdrop_shows(0) && !strcmp(address, "https://cdn.discordapp.com/oncord/background/0123456789abcdef.webp"));
    now += PICTURE_WAIT_MS + 1;
    assert(!overlay());
    load("0123456789abcdef 800 1000 25");
    assert(overlay() == 1);
    // Phoenix's other pictures are painted as before
    float other[4] = {10, 10, 40, 40};
    pi_hook(window, other, other, other, &arcs[3], 0, 0);
    assert(painted == 1 && arcs[3] == 0);
    painted = 0;
    // also those far outside the window, near the square's place or where no int goes
    static const float far_[][4] = {{-7000, 300, 9000, 700}, {-7010, 0, 64, 64}, {-7000, 40, 64, 64}, {-7000, 0, 40, 40}, {-6990, 0, 40, 64},
        {-3e11f, 0, 64, 64}, {-INFINITY, 0, 64, 64}, {INFINITY, 0, 64, 64}, {NAN, 0, 64, 64}, {-7000, 0, INFINITY, 64}, {-7000, NAN, 64, 64}, {-8800, 0, 64, 64}};
    for (size_t i = 0; i < COUNT(far_); i++) {
        arcs[3] = 1;
        pi_hook(window, far_[i], far_[i], other, &arcs[3], 0, 0);
        assert(painted == (int)i + 1 && !npictures);
    }
    arcs[3] = painted = 0;
    there(&arcs[0]);
    assert(!painted && arcs[0] == 2 && npictures == 1 && later && !overlay());
    later();
    assert(shows == 1 && !backdrop_shows(-1));

    // it covers the window, whatever its shape, and only the box's piece shows
    struct quad q = {.x = 375, .y = 33, .w = 1225, .h = 967};
    float half = 0.5f;
    memcpy(mem + WINDOW_OPACITY, &half, 4);
    memcpy(mem + WINDOW_SIZE, full + 2, 8);
    backdrop_paint(window, &q, 2, full);
    assert(painted == 1 && arcs[0] == 2 && fabsf(seen_got - 0.125f) < 0.0001f);
    assert(at_got[0] == 0 && at_got[2] == 1600 && at_got[3] == 2000 && at_got[1] == -500 && clip_got[0] == 375 && clip_got[3] == 967);
    memcpy(&half, mem + WINDOW_OPACITY, 4);
    assert(half == 0.5f);

    // another strength loads nothing. Another picture does, and the first one is given back
    asked = painted = 0;
    load("0123456789abcdef 800 1000 60");
    assert(!overlay() && !asked && backdrops[REGIONS].strength == 0.6f);
    load("fedcba9876543210 800 1000 60");
    assert(overlay() == 1 && !backdrop_shows(1) && arcs[0] == 2);
    picture_give_back(window);
    picture_give_back(window);
    assert(painted == 1 && arcs[0] == 1);
    there(&arcs[1]);
    assert(backdrop_shows(1) && arcs[1] == 2);
    // a part shows more or less of the window's, or nothing of it
    memcpy(mem + WINDOW_OPACITY, &one_, 4);
    painted = 0;
    load_part("fedcba9876543210 800 1000 60", "members", "- 0 0 10");
    backdrop_paint(window, &q, REGION_MEMBERS, full);
    assert(painted == 1 && seen_got == 0.1f && backdrop_shows(REGION_MEMBERS) && !overlay());
    backdrop_paint(window, &q, REGION_SIDEBAR, full);
    assert(seen_got == 0.6f);
    load_part("fedcba9876543210 800 1000 60", "members", "- 0 0 0");
    assert(!backdrop_shows(REGION_MEMBERS) && backdrop_shows(REGION_RAIL));
    static const char *const no[] = {"- 0 0 101", "x 0 0 10", "-", "-0 0 0 10", "0123456789abcdef 0 0 10"};
    for (size_t i = 0; i < COUNT(no); i++) {
        load_part("fedcba9876543210 800 1000 60", "members", no[i]);
        assert(!backdrops[REGION_MEMBERS].set);
    }
    // its own covers it alone. Until that is loaded, and for good if it's missing, the window's shows
    float members[4] = {1335, 82, 265, 918};
    load_part("fedcba9876543210 800 1000 60", "members", "00000000000000aa 100 100 30");
    assert(backdrop_shows(REGION_MEMBERS) && overlay() == 1);
    backdrop_paint(window, &q, REGION_MEMBERS, members);
    assert(at_got[2] == 1600 && seen_got == 0.6f);
    there(&arcs[3]);
    assert(npictures == 2);
    backdrop_paint(window, &q, REGION_MEMBERS, members);
    assert(at_got[2] == 918 && at_got[3] == 918 && at_got[1] == 82 && at_got[0] == 1335 + (265 - 918) / 2.0f && seen_got == 0.3f);
    // the server list's box is the whole window: its picture is only in the column, the window's in the rest
    struct quad whole = {.w = 1600, .h = 1000};
    float column[4] = {0, 0, 72, 1000};
    load_part("fedcba9876543210 800 1000 60", "rail", "00000000000000aa 100 100 30");
    painted = 0;
    backdrop_paint(window, &whole, REGION_RAIL, column);
    assert(painted == 2 && clip_got[0] == 0 && clip_got[2] == 72 && seen_got == 0.3f);
    load_part(NULL, "rail", "00000000000000aa 100 100 30");
    painted = 0;
    backdrop_paint(window, &whole, REGION_RAIL, column);
    assert(painted == 1 && !backdrop_shows(REGION_MEMBERS));
    picture_give_back(window);
    load("fedcba9876543210 800 1000 60");
    picture_give_back(window);
    assert(arcs[3] == 0 && arcs[1] == 1 && overlay() == 1);
    there(&arcs[1]);
    // several at once, whatever their shape and the zoom, in any order: each is taken for the right one
    static const float zooms[] = {1, 1.25f, 1.5f, 2}, ratios[] = {4, 0.25f, 12.5f, 2.65f, 0.2f, 1.6f, 5000, 1 / 5000.0f};
    for (size_t z = 0; z < COUNT(zooms); z++)
        for (size_t r = 0; r < COUNT(ratios); r++) {
            char line[4][64];
            static const char *const parts_[] = {"window", "rail", "sidebar", "members"};
            zoom = zooms[z];
            load(NULL);
            picture_give_back(window);
            pictures_clear();
            for (int i = 0; i < 4; i++) {
                snprintf(line[i], sizeof line[i], "00000000000000c%d 100 100 30", i);
                pictures_read(parts_[i], strlen(parts_[i]), line[i]);
            }
            pictures_done();
            assert(overlay() == 4 && nplaces == 4 && !npictures);
            float left[4];
            memcpy(left, places, sizeof left);
            int64_t many[4] = {1, 1, 1, 1};
            for (int k = 3; k >= 0; k--) painted_at(left[k], ratios[(r + (size_t)k) % COUNT(ratios)], &many[k]);
            assert(npictures == 4 && !overlay());
            for (int i = 0; i < 4; i++) assert(backdrops[i ? i - 1 : REGIONS].picture == i && pictures[i].image == &many[i] && many[i] == 2);
            load(NULL);
            picture_give_back(window);
            for (int i = 0; i < 4; i++) assert(many[i] == 1);
        }
    zoom = 1;
    // one that comes too late isn't taken
    load(NULL);
    there(&arcs[2]);
    picture_give_back(window);
    assert(!npictures && arcs[1] == 1 && arcs[2] == 1);
    puts("ok");
    return 0;
}
"""
)


def test_native():
    for sanitizer in (None, "address"):
        out = run(CODE, sanitizer=sanitizer)
        assert out is None or out.strip() == "ok", out


if __name__ == "__main__":
    test_convert()
    test_page()
    test_one_part()
    test_native()
    print("pictures ok")
