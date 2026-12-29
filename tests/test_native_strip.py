# SPDX-License-Identifier: GPL-3.0-or-later
"""The night sky on oncord's pages (preload/ui/strip.c): it moves for a while after a click, then rests."""

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from native_c import defines, function, run

UI = ROOT / "preload" / "ui"
STRIP = (UI / "strip.c").read_text(encoding="utf-8")
PAGE = (UI / "page.c").read_text(encoding="utf-8")
WIDGETS = (UI / "widgets.c").read_text(encoding="utf-8")
CODE = (
    "#include <assert.h>\n#include <stdio.h>\n#include <string.h>\n"
    + defines((UI / "ui.h").read_text(encoding="utf-8"), "DRIFT_STEP_MS")
    + "\n"
    + defines(STRIP, "SKY_MS", "SKY_SLOWS_MS", "CLOUDS_TURN")
    + r"""
enum { TAB_ONCORD, TAB_PLUGINS, TAB_THEMES };
static int oncord_tab;
static long long now = 1000, sky_until;
static long long oncord_now_ms(void) { return now; }
static long open_plugin = 3, editing = 2;
static int all_news = 1;
static int colour_part_first = 1;
static const char *asking = "A";
struct plugin { const char *name; int on; };
struct state_table { struct plugin *op; size_t nop; };
static struct plugin option = {"motion", 1};
static struct state_table table = {&option, 1};
static const struct state_table *state_ui(void) { return &table; }
"""
    + "\n".join(function(STRIP, name) for name in ("sky_wake", "sky_still", "sky_left", "clouds_move", "clouds_drift"))
    + "\n"
    + function(PAGE, "page_reset")
    + r"""
static float draw(int times) {   // that many draws, a step apart
    float px = 0;
    for (int i = 0; i < times; i++) now += DRIFT_STEP_MS, px = clouds_drift();
    return px;
}
int main(void) {
    assert(!sky_left());
    float start = draw(5);
    page_reset();
    assert(open_plugin == -1 && editing == -1 && !all_news && !colour_part_first && sky_left() == SKY_MS);
    // the user is still to open the Themes page after "Start Editing"
    colour_part_first = 2;
    page_reset();
    assert(colour_part_first == 2);
    oncord_tab = TAB_THEMES;
    page_reset();
    assert(colour_part_first == 1);
    page_reset();
    assert(!colour_part_first);
    oncord_tab = TAB_ONCORD;
    float moved = draw(50) - start;
    assert(moved > 45 && moved < 55);   // 10 px a second
    draw(SKY_MS / DRIFT_STEP_MS);
    assert(!sky_left() && draw(1) == draw(50));   // at rest
    sky_wake();
    oncord_tab = TAB_PLUGINS;   // too much to draw again
    assert(draw(1) == draw(50));
    oncord_tab = TAB_ONCORD;
    option.on = 0;   // the switch on General
    sky_wake();
    assert(!sky_left() && draw(1) == draw(50));
    table.nop = 0;   // an older proxy doesn't have it
    assert(sky_left() && draw(1) != draw(50));
    puts("ok");
    return 0;
}
"""
)


def test_sky():
    out = run(CODE)
    assert out is None or out.strip() == "ok", out


def test_buttons_fit_a_small_window():
    """At 175 % and more the strip's buttons go below each other instead of being cut off."""
    plugins = function(PAGE, "view_tab_plugins")
    assert re.search(r'GAP\(DO\(FLEX_WRAP, ROW\(NEW\(\)\)\), 8\), view_strip_button\("oncord-restart-now"', plugins), (
        plugins
    )
    (holder,) = re.findall(r"if \(button\) front = (.*);", function(STRIP, "view_strip"))
    assert "FLEX_NONE" not in holder and "ADD_FIXED" not in holder, holder

    banner = function(PAGE, "view_banner")
    assert "left = DO(FLEX_WRAP" in banner and "view_share(F(NODE_MARGIN_LEFT, F(PAD, intro" in banner, banner
    for name, code in (("view_strip_button", STRIP), ("view_strip", STRIP), ("view_grid", WIDGETS)):
        assert re.search(r"view_(wide|share)\(", function(code, name)), f"{name}: can't get narrower"


WIDE = (
    "#include <assert.h>\n#include <stdint.h>\n#include <stdio.h>\n#include <string.h>\n"
    + defines(WIDGETS, "STYLE_GROW", "STYLE_WIDTH")
    + r"""
enum { NODE_STYLE, MIN_W, FLEX_1, FLEX_NONE };
static uint8_t style[0x300];
static int have = 1, flex;
static float least;
static uint8_t *style_of(void **node) { return *node == style ? style : NULL; }
#define B 0
#define fits(b, i) (have)
#define at(i) style_of
static void *set(void *node, float px) { least = px; return node; }
#define F(fn, node, px) set(node, px)
static void *how(void *node, int fn) { flex = fn; return node; }
#define DO(fn, node) how(node, fn)
"""
    + "\n".join(function(WIDGETS, name) for name in ("view_wide", "view_share"))
    + r"""
static float number(int field, uint32_t tag) {
    uint32_t t;
    float f;
    memcpy(&t, style + field, 4), memcpy(&f, style + field + 4, 4);
    assert(t == tag);
    return f;
}
int main(void) {
    least = -1;
    assert(view_share(style, 180) == style);
    assert(least == 0 && number(STYLE_WIDTH, 0) == 180 && number(STYLE_GROW, 1) == 1);
    view_wide(style, 90, 0);
    assert(least == 0 && number(STYLE_WIDTH, 0) == 90 && number(STYLE_GROW, 1) == 0);
    have = 0;   // a Phoenix whose NODE_STYLE isn't known
    memset(style, 7, sizeof style);
    view_share(style, 180);
    assert(least == 180 && flex == FLEX_1);
    view_wide(style, 90, 0);
    assert(least == 90 && flex == FLEX_NONE && style[STYLE_WIDTH] == 7);
    puts("ok");
    return 0;
}
"""
)


def test_wide():
    out = run(WIDE)
    assert out is None or out.strip() == "ok", out


if __name__ == "__main__":
    test_sky()
    test_wide()
    test_buttons_fit_a_small_window()
    print("strip ok")
