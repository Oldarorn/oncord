# SPDX-License-Identifier: GPL-3.0-or-later
"""InAppNotices' native half: a banner has the theme's colours (preload/core/theme.h), and the fixed dark ones without
a theme."""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from native_c import NATIVE, THEME, function, run

src = (ROOT / "plugins" / "in_app_notices" / "native.c").read_text(encoding="utf-8")
start = src.index("enum {\n    IAN_BG,")

CODE = (
    "#include <assert.h>\n#include <stdint.h>\n#include <string.h>\n"
    + THEME
    + src[start : src.index("static void ian_find_tokens")]
    + function(src, "ian_rgba")
    + "\n"
    + (NATIVE / "text_colour.h").read_text(encoding="utf-8")
    + r"""
#define CALL_OUT(f, out, ...) (f)((out), __VA_ARGS__)
#define NATIVE_AT(b, i) fns[i]
enum { IAN_TEXT_NEW, IAN_TEXT_INTO_ANY };
static void *fns[2];
static struct { uintptr_t div_location; } page_build, *B = &page_build;
static uintptr_t base;
typedef uint8_t ian_buf[0x400] __attribute__((aligned(16)));
typedef void *(*ian_into_any_fn)(void *out, void *from);
typedef void *(*ian_text_new_fn)(void *out, uint32_t style, void *text, const void *location);
static uint32_t drawn[2];
static void *fake_new(void *out, uint32_t style, void *text, const void *loc) {
    (void)style, (void)text, (void)loc;
    return out;
}
static void *fake_any(void *out, void *text) {
    memcpy(drawn, (char *)text + 0x2d8, sizeof drawn);
    return out;
}
static void ian_push(uint8_t *div, void *any) { (void)div, (void)any; }
"""
    + function(src, "ian_push_text")
    + r"""
int main(void) {
    fns[IAN_TEXT_NEW] = fake_new;
    fns[IAN_TEXT_INTO_ANY] = fake_any;
    ian_push_text(NULL, "hi", 3, 0x11223344);
    assert(drawn[0] == 10 && drawn[1] == 0x11223344);
    static uint64_t theme[26];
    static uint32_t data[64], out[IAN_NCOLOURS];
    static const int in[] = {0, 0x70 / 4, 0x10 / 4};
    for (int k = 0; k < IAN_NCOLOURS; k++) assert(ian_token_names[k]), ian_tokens[k] = 7 * k;
    ian_tokens[IAN_ACCENT] = -1;   // a name this Phoenix doesn't have
    for (uint64_t tag = 0; tag < 4; tag++) {
        memset(data, 0, sizeof data);
        for (int k = 0; tag < 3 && k < IAN_ACCENT; k++) data[in[tag] + 7 * k] = 0x1000u + k;
        theme[2] = tag;
        theme[3] = (uintptr_t)data;
        ian_rgba((uint8_t *)theme, out);
        for (int k = 0; k < IAN_NCOLOURS; k++)
            assert(out[k] == (tag < 3 && k != IAN_ACCENT ? 0x1000u + k : ian_fallback[k]));
    }
    ian_rgba(NULL, out);
    assert(!memcmp(out, ian_fallback, sizeof out));
    puts("InAppNotices native ok");
    return 0;
}
"""
)
out = run(CODE)
print("SKIPPED: no C compiler" if out is None else out.strip())

PLACE = (
    r"""#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define IAN_SHOWN 3
#define IAN_KEEP 16
#define IAN_FRESH_MS 1500
enum { SIDEBAR_VIEW, PAGE_VIEW };
enum { IAN_FREE, IAN_OURS, IAN_COVERED };
struct ian_notice { const char *title, *body; long long since; int ms; };
static struct ian_notice ian_q[IAN_KEEP];
static int ian_n, ian_place, ian_gave_up, ov_quiet, on = 1, said, asked[2];
static long long ian_settings_at, ian_ran_at, clock_ = 1000;
static void *(*page_over)(void *), *orig_page_scroll;
static void *over(void *box) { return box; }
static int getpid(void) { return 7; }
static int ian_on(void) { return on; }
static long long oncord_now_ms(void) { return clock_; }
static void ian_say_active(int pid) { said = pid; }
static void rd_redraw(int slot) { asked[slot]++; }
"""
    + "\n".join(function(src, f) for f in ("ian_go", "ian_run", "ian_expire", "ian_ask_settings", "ian_settings_cb"))
    + r"""
static void add(long long since) { ian_q[ian_n++] = (struct ian_notice){"t", "b", since, 5000}; }
int main(void) {
    page_over = over, orig_page_scroll = &on;
    ian_ask_settings(1);
    assert(!asked[SIDEBAR_VIEW]);
    add(clock_);
    ian_run(clock_);
    ian_ask_settings(0);   // Settings may be open behind a window that was minimised
    assert(asked[SIDEBAR_VIEW] == 1 && !asked[PAGE_VIEW]);
    clock_ += 1000;
    ian_settings_cb(0);    // one of Discord's pages, after a second of its five
    assert(ian_place == IAN_COVERED && said == -7);
    for (int k = 0; k < 60; k++) {
        clock_ += 500;
        ian_settings_cb(0);
        assert(!ian_expire(clock_));
    }
    assert(clock_ - ian_q[0].since == 1000);
    ian_settings_cb(1);    // oncord's page: the time runs, and the page is drawn again
    assert(ian_place == IAN_OURS && said == 7);
    ian_ask_settings(1);
    assert(asked[PAGE_VIEW] == 1);
    for (int k = 0; k < 7; k++) {
        clock_ += 500;
        ian_settings_cb(1);
        assert(!ian_expire(clock_));
    }
    clock_ += 500;
    assert(ian_expire(clock_) && !ian_n);
    ian_settings_cb(0);
    for (int k = 0; k < 10; k++) add(0);
    ian_q[9].title = "newest";
    clock_ += IAN_FRESH_MS;
    ian_expire(clock_);
    assert(ian_place == IAN_COVERED);
    clock_ += 1;           // nothing drew them any more: closed
    ian_expire(clock_);
    assert(ian_place == IAN_FREE && said == 7 && ian_n == IAN_SHOWN && !strcmp(ian_q[2].title, "newest"));
    page_over = NULL;      // a Phoenix whose page can't show them
    ian_settings_cb(1);
    assert(ian_place == IAN_COVERED);
    on = 0;
    ian_settings_cb(1);
    assert(ian_place == IAN_FREE && said == 7);
    on = 1, ian_n = 0;     // while the user chooses a part of Discord the time stops, too
    add(clock_);
    clock_ += 1000;
    ian_run(clock_);
    ov_quiet = 1;
    clock_ += 60000;
    assert(!ian_expire(clock_) && ian_place == IAN_FREE && said == 7);
    ov_quiet = 0;
    clock_ += 3900;
    assert(!ian_expire(clock_) && ian_n == 1);
    clock_ += 100;
    assert(ian_expire(clock_) && !ian_n);
    puts("InAppNotices in Settings ok");
    return 0;
}
"""
)
out = run(PLACE)
print("SKIPPED: no C compiler" if out is None else out.strip())
