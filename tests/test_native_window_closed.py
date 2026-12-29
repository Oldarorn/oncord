# SPDX-License-Identifier: GPL-3.0-or-later
"""EditUsers' and SendTimestamps' own windows: a timer doesn't touch Discord's window once that is closed."""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from native_c import PAGES, function, run

USERS = (ROOT / "plugins" / "edit_users" / "native.c").read_text(encoding="utf-8")
TIMES = (ROOT / "plugins" / "send_timestamps" / "native.c").read_text(encoding="utf-8")
BEFORE = (
    PAGES
    + r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { EU_NFIELDS = 3, EU_STEP_MS = 40, EU_STEPS = 8, EU_WINDOW_FOCUS = 16, DL_VIEW = 1 };
struct entity { uint64_t id, counts; };
static int there = 1, asked;
static int entity_alive(const void *handle) { return ((const struct entity *)handle)->id == 7 && there; }
static uint8_t *window;
static int focused;
static void cb_focus(void *w, const uint64_t *id, void *app) { (void)app, focused = (int)*id, ((uint8_t *)w)[0]++; }
static int rd_after(int ms, void (*fn)(void)) { (void)ms, (void)fn; return asked++, 0; }
static void rd_redraw(int view) { (void)view; }
static void dl_own_window(int open) { (void)open; }
static int eu_open, eu_shown, eu_looks, st_open;
static uint64_t eu_before, eu_focus_id[EU_NFIELDS], st_before;
static void *eu_window, *eu_app, *st_window, *st_app;
static struct entity eu_view = {7, 8}, st_view = {7, 8};
static void eu_give_focus(uint64_t id) { cb_focus(eu_window, &id, eu_app); }
"""
)
MAIN = r"""
int main(void) {
    for (int k = 0; k < 2; k++) {
        window = page_new();
        there = 1, focused = asked = 0;
        eu_open = st_open = eu_shown = 1, eu_window = st_window = window, eu_before = st_before = 5;
        if (k) {
            page_gone(window);
            there = 0;
        }
        eu_next_field();
        assert(asked == !k);
        eu_close();
        assert(focused == (k ? 0 : 5) && !eu_open);
        focused = 0;
        st_close();
        assert(focused == (k ? 0 : 5) && !st_open);
    }
    puts("ok");
    return 0;
}
"""


def test_window_closed():
    names = [n for n in ("eu_there", "eu_focused", "eu_close", "eu_next_field") if n + "(" in USERS]
    out = run(BEFORE + "\n".join(function(USERS, n) for n in names) + "\n" + function(TIMES, "st_close") + MAIN)
    assert out is None or out.strip() == "ok", out


if __name__ == "__main__":
    test_window_closed()
    print("closed window ok")
