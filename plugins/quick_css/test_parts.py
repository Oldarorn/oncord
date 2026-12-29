# SPDX-License-Identifier: GPL-3.0-or-later
"""A colour for one part of the window: from the CSS to native-palette.txt, and which box gets it."""

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from native_c import function, run

tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["XDG_CONFIG_HOME"] = os.environ["ONCORD_DATA_DIR"] = tmp.name
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(ROOT / "core"))
import window_parts

import oncord  # noqa: F401
import plugin_loader

HERE = pathlib.Path(__file__).parent
GRADIENT = (HERE / "native.gradient.c").read_text(encoding="utf-8")
STRUCT = (
    "#define GRADIENT_STOPS 6\n"
    + GRADIENT[GRADIENT.index("struct gradient {") : GRADIENT.index("static struct gradient")]
)
CODE = (
    r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HAVE_REGION_RENDER_START
#define WINDOW_SIZE 8
#define NUMBER(usual, other) (usual)
#define CALL_OUT(f, out, ...) (f)((out), __VA_ARGS__)
enum { PAINT_QUAD, CURRENT_VIEW, REGION_RENDER };
static const uint8_t REGION_RENDER_START[17];
static int hooks;
static void *hooked(void *with) { hooks++; return with; }
#define fits(b, i) 1
#define hook_at(fn, usual, with) ((void)(usual), hooked((void *)fake_render), (void)(with), (void *)fake_render)
static void *fake_render(void *out, const uint8_t *view, void *window, void **cx) { (void)view; (void)window; (void)cx; return out; }
static int reads;
static int mem_read(void *out, const void *p, size_t n) { reads++; return p ? memcpy(out, p, n), 1 : 0; }
static const char *const NAMES[] = {"background-base-lowest", "background-base-lower", "background-base-low", "text-default"};
"""
    + (ROOT / "preload" / "native" / "quad.h").read_text(encoding="utf-8")
    + function((ROOT / "preload" / "native" / "chat_rows.h").read_text(encoding="utf-8"), "cr_hsla")
    + "\n"
    + "\n".join(function(GRADIENT, name) for name in ("gr_abs", "gr_min", "gr_max", "gr_channel", "gr_rgb", "gr_hsla"))
    + "\n"
    + STRUCT
    + function(GRADIENT, "gr_steps")
    + "\n"
    + function(GRADIENT, "gr_parse")
    + "\n"
    + (HERE / "native.parts.c")
    .read_text(encoding="utf-8")
    .replace(
        '#include "../../preload/native/regions.h"\n',
        "#define NATIVE_MAC 0\n" + (ROOT / "preload" / "native" / "regions.h").read_text(encoding="utf-8"),
    )
    + r"""
static long palette_token(const char *name, size_t n) {
    for (long i = 0; i < 4; i++)
        if (strlen(NAMES[i]) == n && !memcmp(NAMES[i], name, n)) return i;
    return -1;
}
static uint64_t mem[(0x2e30 + 24) / 8 + 1];
static uint8_t *window = (uint8_t *)mem;
static uint64_t stack[40];
static void drawing(size_t n, const uint64_t *views) {
    uint64_t v[3] = {40, (uintptr_t)stack, n};
    if (n) memcpy(stack, views, n * 8);
    memcpy(window + 0x2e30, v, sizeof v);
}
#define IN(...) drawing(sizeof((uint64_t[]){__VA_ARGS__}) / 8, (uint64_t[]){__VA_ARGS__})
// what a box of this colour becomes
static uint32_t box(uint32_t rgb, float x, float y, float w, float h) {
    struct quad q = {.x = x, .y = y, .w = w, .h = h, .solid = gr_hsla(rgb)}, was = q, out;
    int part = -1, other = parts_paint(window, &q, &out, &part);
    if (other && gr_rgb(out.solid) != rgb) assert(part >= 0);
    assert(!memcmp(&q, &was, sizeof q));
    if (other) assert(out.x == x && out.h == h && out.solid.a == 1);
    return other ? gr_rgb(out.solid) : rgb;
}
enum { LISTS = 0x121214, CHAT = 0x1a1a1e, PANEL = 0x202024 };
enum { RAIL = 100, SIDEBAR, HEADER, MAIN, MEMBERS, ACCOUNT, THREAD, ROOT = 1, INNER = 7 };
int main(void) {
    float size[2] = {1600, 1000};
    memcpy(window + WINDOW_SIZE, size, sizeof size);
    assert(!region_use() && !region_use() && hooks == 1);   // two plugins, one hook
    static uint8_t view[0x1400];
    for (int kind = 0; kind < 9; kind++) {
        void *cx[2] = {NULL, (void *)(uintptr_t)(kind < REGIONS ? RAIL + kind : INNER)};
        view[REGION_KIND] = (uint8_t)kind;
        assert(oncord_region(view, view, window, cx) == view);
    }
    assert(region_of(MEMBERS) == REGION_MEMBERS && region_of(INNER) == -1 && region_of(0) == -1);

    static const char *const bad[] = {"", "12", "0102030", "010203ff0", "zz0203ff"};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) parts_read("rail", 4, bad[i]);
    parts_read("nope", 4, "010203ff");
    parts_read("rai", 3, "010203ff");
    assert(!nparts);
    static const char *const lines[] = {"rail", "sidebar", "header", "main", "members", "panel", "thread"};
    for (int i = 0; i < REGIONS; i++) {
        char value[9];
        snprintf(value, sizeof value, "a000%02xff", i + 1);
        parts_read(lines[i], strlen(lines[i]), value);
        parts_read(lines[i], strlen(lines[i]), value);
    }
    assert(nparts == REGIONS);
    uint32_t theme[] = {LISTS << 8 | 0xff, CHAT << 8 | 0xff, PANEL << 8 | 0xff, 0xf0f0f0ff};
    parts_theme(theme);

    // each region's own background, also from a view inside it, and nothing else in it
    IN(ROOT, SIDEBAR);
    assert(box(LISTS, 73, 33, 302, 967) == 0xa00002 && box(CHAT, 73, 33, 302, 967) == CHAT);
    IN(ROOT, SIDEBAR, INNER);
    assert(box(LISTS, 80, 33, 20, 20) == 0xa00002 && box(0x121215, 80, 33, 20, 20) == 0x121215);
    IN(ROOT, HEADER);
    assert(box(CHAT, 400, 33, 20, 20) == 0xa00003);
    IN(ROOT, MAIN);
    assert(box(CHAT, 400, 33, 20, 20) == 0xa00004 && box(PANEL, 400, 33, 20, 20) == PANEL && box(LISTS, 400, 33, 20, 20) == LISTS);
    IN(ROOT, MEMBERS);
    assert(box(CHAT, 1335, 82, 265, 918) == 0xa00005);
    IN(ROOT, THREAD);
    assert(box(CHAT, 1121, 33, 479, 967) == 0xa00007);

    // where each part is, for a gradient or a picture of its own: its biggest box, not one in it
    float in[4];
    parts_area(window, REGION_MEMBERS, in);
    assert(in[0] == 1335 && in[1] == 82 && in[2] == 265 && in[3] == 918);
    IN(ROOT, MEMBERS);
    box(CHAT, 1340, 90, 20, 20);
    parts_area(window, REGION_MEMBERS, in);
    assert(in[0] == 1335 && in[2] == 265);
    parts_area(window, REGION_SIDEBAR, in);
    assert(in[0] == 73 && in[2] == 302);

    // what the window paints itself, by its place
    IN(ROOT);
    assert(box(LISTS, 0, 0, 1600, 1000) == 0xa00001 && box(LISTS, 375, 32, 1225, 968) == LISTS);
    assert(box(CHAT, 375, 33, 1225, 967) == 0xa00004 && box(CHAT, 375, 33, 736, 967) == 0xa00004);
    assert(box(PANEL, 8, 934, 359, 58) == 0xa00006 && box(PANEL, 8, 700, 359, 292) == 0xa00006);
    // Settings and a notice at the top
    assert(box(CHAT, 100, 40, 1400, 920) == CHAT && box(CHAT, 101, 41, 253, 918) == CHAT && box(PANEL, 354, 41, 1145, 918) == PANEL && box(PANEL, 500, 40, 280, 64) == PANEL);

    // the header shares the chat's place, and the server list is a column though its box is the window
    IN(ROOT);
    box(CHAT, 375, 33, 1225, 967);
    parts_area(window, REGION_HEADER, in);
    assert(in[0] == 375 && in[1] == 33 && in[2] == 1225 && in[3] == 967);
    box(PANEL, 8, 934, 359, 58);
    parts_area(window, REGION_PANEL, in);
    assert(in[0] == 8 && in[1] == 934 && in[3] == 58);
    box(LISTS, 0, 0, 1600, 1000);
    parts_area(window, REGION_RAIL, in);
    assert(!in[0] && !in[1] && in[2] == parts_lists_left && in[3] == 1000);

    // Scroll bars, their track and a short list's long thumb, and tall pictures aren't the part they are in, at any
    // zoom. Any colour can come here (native.nitro.c)
    static const struct { int view, kind; float x, y, w; } lists[] = {
        {SIDEBAR, REGION_SIDEBAR, 73, 33, 302}, {MAIN, REGION_MAIN, 375, 33, 960}, {MEMBERS, REGION_MEMBERS, 1335, 82, 265}, {THREAD, REGION_THREAD, 1121, 33, 479}};
    parts_watch = window;
    for (float zoom = 1; zoom <= 2; zoom += 0.25f)
        for (size_t i = 0; i < sizeof lists / sizeof *lists; i++) {
            struct quad part_ = {.x = lists[i].x, .y = lists[i].y, .w = lists[i].w, .h = 1000 - lists[i].y}, in_ = part_;
            IN(ROOT, SIDEBAR);
            parts_here(window, &(struct quad){.x = 73, .y = 33, .w = 302, .h = 967}, 7);
            IN(ROOT);
            parts_here(window, &(struct quad){.x = 8, .y = 934, .w = 359, .h = 58}, 7);
            IN(ROOT, lists[i].view);
            assert(parts_here(window, &part_, 7) == lists[i].kind);
            float right = part_.x + part_.w;
            const float inner[][4] = {{right - 7 * zoom, part_.y + 2, 4 * zoom, 996 - part_.y}, {right - 7 * zoom, part_.y + 2, 4 * zoom, 700},
                {right - 14 * zoom, part_.y, 14 * zoom, part_.h}, {part_.x + 16, 100, 220, 560}, {part_.x + 16, 300, 220, 900}};
            for (size_t k = 0; k < sizeof inner / sizeof *inner; k++)
                for (int tokens = 1; tokens < 8; tokens++) {
                    memcpy(&in_.x, inner[k], sizeof inner[k]);
                    parts_here(window, &in_, tokens);
                }
            assert(!memcmp(parts_seen[lists[i].kind], &part_.x, 16) && !memcmp(parts_at[lists[i].kind], &part_.x, 16));
            assert(parts_lists_left == 73 && parts_lists_right == 375);
            IN(ROOT);
            assert(box(CHAT, 375, 33, 1225, 967) == 0xa00004 && box(PANEL, 8, 934, 359, 58) == 0xa00006);
            // your name under the mouse, in the account panel
            assert(parts_here(window, &(struct quad){.x = 16, .y = 942, .w = 184, .h = 44}, 7) == REGION_PANEL && parts_seen[REGION_PANEL][2] == 359);
        }
    // Friends with "Active Now", and a forum: the chat's part is the whole middle, also with a banner over it
    for (int banner = 0; banner <= 42; banner += 42) {
        memset(parts_seen, 0, sizeof parts_seen);
        const struct quad whole = {.x = 375, .y = 33 + banner, .w = 1225, .h = 967 - banner};
        IN(ROOT);
        assert(box(CHAT, 375, whole.y, 1225, whole.h) == 0xa00004);
        IN(ROOT, MAIN, INNER);
        assert(box(CHAT, 375, whole.y, 1225, whole.h) == 0xa00004 && box(CHAT, 375, whole.y + 49, 1225, whole.h - 49) == 0xa00004);
        assert(box(CHAT, 1240, whole.y + 49, 360, whole.h - 49) == 0xa00004);
        assert(!memcmp(parts_seen[REGION_MAIN], &whole.x, 16) && !memcmp(parts_at[REGION_MAIN], &whole.x, 16));
    }
    parts_watch = NULL;
    // what was wrong is put right by the next frame drawn from scratch
    parts_lists_left = 368, parts_lists_right = 372;
    IN(ROOT, SIDEBAR);
    box(LISTS, 73, 33, 302, 967);
    IN(ROOT);
    assert(box(CHAT, 375, 33, 1225, 967) == 0xa00004);

    // a part's own gradient. What can't be read is only its colour
    parts_read("thread", 6, "a00007ff 0 10000 010203@0 0a0b0c@1000");
    assert(parts[REGION_THREAD].gradient && parts[REGION_THREAD].blend.n == 2 && parts[REGION_THREAD].blend.y == 1);
    // on a light theme it's light: its texts are dark
    struct gradient *blend = &parts[REGION_THREAD].blend;
    assert(blend->c[0].l < 0.02f);
    uint32_t bright[] = {LISTS << 8 | 0xff, CHAT << 8 | 0xff, PANEL << 8 | 0xff, 0x303035ff};
    parts_theme(bright);
    assert(blend->c[0].l > 0.98f && blend->c[1].l > 0.9f && gr_abs(blend->c[0].h - parts[REGION_THREAD].picked.c[0].h) < 0.001f);
    parts_theme(theme);
    assert(blend->c[0].l < 0.02f);
    parts_read("thread", 6, "a00007ff 0 10000 fafafa@0 808080@1000");
    assert(blend->c[0].l < 0.1f && blend->c[1].l == 0.35f && blend->steps > 1);
    parts_read("thread", 6, "a00007ff 0 10000 010203@0");
    assert(!parts[REGION_THREAD].gradient && parts[REGION_THREAD].set);
    parts_read("thread", 6, "a00007ff");
    assert(!parts[REGION_THREAD].gradient);

    // a fade keeps its see-through end
    struct quad q = {.kind = 1, .y = 934, .w = 72, .h = 16, .c0 = gr_hsla(LISTS), .c1 = gr_hsla(LISTS)}, out;
    q.c0.a = 0;
    int part = -1;
    assert(parts_paint(window, &q, &out, &part) && part == REGION_RAIL && gr_rgb(out.c0) == 0xa00001 && out.c0.a == 0 && gr_rgb(out.c1) == 0xa00001 && out.c1.a == 1);

    // another colour doesn't even look which view it is
    int before = reads;
    assert(box(0x5865f2, 0, 0, 1600, 1000) == 0x5865f2 && reads == before);

    // the user's own chat colour, the same as the account box's: each still by its place
    theme[1] = theme[2] = 0x334455ff;
    parts_theme(theme);
    assert(box(CHAT, 375, 33, 1225, 967) == CHAT && box(0x334455, 375, 33, 1225, 967) == 0xa00004 && box(0x334455, 8, 934, 359, 58) == 0xa00006);
    theme[1] = 0x33445500;   // see-through
    parts_theme(theme);
    IN(ROOT, MEMBERS);
    assert(box(0x334455, 1335, 82, 265, 918) == 0x334455);

    // what lies over everything while the user chooses a part: a ringing call, but no name under the mouse
    struct quad call = {.x = 684, .y = 343, .w = 232, .h = 267, .solid = {0, 0, 0.2f, 1}}, name = call, shade = call;
    name.h = 40, shade.solid.a = 0;
    IN(ROOT);
    parts_look_above(window, &call);
    assert(!parts_above);   // nobody chooses
    parts_watch = window;
    parts_look_above(window, &name);
    parts_look_above(window, &shade);
    IN(ROOT, MAIN);
    parts_look_above(window, &call);
    assert(!parts_above);
    IN(ROOT);
    parts_look_above(window, &call);
    assert(parts_above && !memcmp(parts_above_at, &call.x, sizeof parts_above_at));
    struct quad beside = {.x = 600, .y = 400, .w = 200, .h = 300, .solid = {0, 0, 0.2f, 1}};
    parts_look_above(window, &beside);
    assert(parts_above_at[0] == 600 && parts_above_at[1] == 343 && parts_above_at[2] == 316 && parts_above_at[3] == 357);
    parts_watch = view;   // another window's parts aren't noted
    memset(parts_seen, 0, sizeof parts_seen);
    IN(ROOT, MEMBERS);
    box(0x334455, 1335, 82, 265, 918);
    assert(!parts_seen[REGION_MEMBERS][2]);
    parts_watch = NULL;

    // a window that isn't as expected, and more views than it looks at
    theme[1] = 0x334455ff;
    parts_theme(theme);
    uint64_t v[3] = {2, (uintptr_t)stack, 3};
    memcpy(window + 0x2e30, v, sizeof v);
    assert(box(LISTS, 0, 0, 1600, 1000) == LISTS);
    v[0] = 4, v[1] = 0;
    memcpy(window + 0x2e30, v, sizeof v);
    assert(box(LISTS, 0, 0, 1600, 1000) == LISTS);
    uint64_t many[40];
    for (int i = 0; i < 40; i++) many[i] = INNER;
    many[39] = MEMBERS;
    drawing(40, many);
    assert(box(0x334455, 1335, 82, 265, 918) == 0xa00005);

    parts_clear();
    // for a picture the part is known without a colour of its own
    IN(ROOT, MEMBERS);
    struct quad members = {.x = 1335, .y = 82, .w = 265, .h = 918, .solid = gr_hsla(0x334455)};
    part = -1;
    assert(!parts_paint(window, &members, &out, &part) && part == REGION_MEMBERS && nitro_on == 0);
    members.solid = gr_hsla(0x334456);
    part = -1;
    assert(!parts_paint(window, &members, &out, &part) && part == -1);

    // more windows than there is room for: the newest are known
    for (uint64_t id = 1000; id < 1100; id++) region_note(id, REGION_THREAD);
    assert(region_of(1099) == REGION_THREAD && region_of(1000) == -1);
    assert(!nparts && !parts[0].set);
    puts("ok");
    return 0;
}
"""
)


def test_native():
    for sanitizer in (None, "address"):
        out = run(CODE, sanitizer=sanitizer)
        assert out is None or out.strip() == "ok", out


def test_css():
    Q = plugin_loader.find("QuickCSS")
    assert {r for regions in window_parts.VARIABLES.values() for r in regions} == set(window_parts.REGIONS)
    assert set(window_parts.REGIONS.values()) <= Q.TOKEN_SET and not set(window_parts.VARIABLES) & Q.TOKEN_SET
    names = [line for line in (HERE / "README.md").read_text(encoding="utf-8").split() if line.startswith("--oncord-")]
    for name in window_parts.VARIABLES:
        assert any(n.startswith(f"--{name}:") for n in names), f"{name} isn't in the README"

    made = Q.compile_css("--a: #0a0b0c; --oncord-server-list: var(--a); --oncord-chat: #ffffffcc;")["colors"]
    assert made == {"&rail": 0x0A0B0CFF, "&main": 0xFFFFFFFF, "&header": 0xFFFFFFFF}, made
    assert Q.palette_text(made) == "&rail\t0a0b0cff\n&header\tffffffff\n&main\tffffffff\n"
    assert Q.compile_css("--oncord-threads: transparent; --oncord-member-list: 10px;")["colors"] == {}
    both = Q.compile_css("--oncord-gradient: linear-gradient(#000, #333); --oncord-chat: red; --oncord-threads: red;")
    assert both["colors"] and not set(window_parts.REGIONS) & both["colors"].keys()


def test_layers():
    under = {"&rail": 1, "&members": 2, "&thread": 3, "background-base-lowest": 4, "text-default": 5}
    window_parts.put_over(under, {"background-base-lower": 6, "&thread": 7})
    assert under == {
        "&rail": 1, "&thread": 7, "background-base-lowest": 4, "background-base-lower": 6, "text-default": 5,
    }  # fmt: skip


if __name__ == "__main__":
    test_native()
    test_css()
    test_layers()
    print("the window's parts ok")
