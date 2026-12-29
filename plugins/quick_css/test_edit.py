# SPDX-License-Identifier: GPL-3.0-or-later
"""Start Editing on the Themes page: closing Settings, which part a click is on, and opening the page for it."""

import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from native_c import PAGES, function, run

EDIT = re.sub(r'#include "[^"]+"\n', "", (HERE / "native.edit.c").read_text(encoding="utf-8"))
REGIONS = (ROOT / "preload" / "native" / "regions.h").read_text(encoding="utf-8")
PANE = (ROOT / "preload" / "native" / "chat_pane.h").read_text(encoding="utf-8")
UI = (ROOT / "preload" / "ui" / "colours.c").read_text(encoding="utf-8")
OVERLAY = (ROOT / "preload" / "native" / "overlay.h").read_text(encoding="utf-8")
NOTICES = (ROOT / "plugins" / "in_app_notices" / "native.c").read_text(encoding="utf-8")
SIDEBAR = (ROOT / "preload" / "ui" / "sidebar.c").read_text(encoding="utf-8")
PAGE = (ROOT / "preload" / "ui" / "page.c").read_text(encoding="utf-8")
ENTITY = (ROOT / "preload" / "core" / "entity.h").read_text(encoding="utf-8")
LIST_CB = function(EDIT, "edit_list_cb")
DRAW = function(NOTICES, "ian_draw")

run(
    PAGES
    + r"""
#pragma GCC diagnostic ignored "-Wunused-variable"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HAVE_THEME_START
#define HAVE_PAINT_QUAD_START
#define NATIVE_LINUX 1
#define NATIVE_MAC 0
#define LOG(...) ((void)0)
#define WINDOW_SIZE 8
enum { CP_TAKE = 1, CP_SWALLOW };
enum { TAB_THEMES = 2 };
"""
    + "\n".join(
        re.findall(
            r"^#define CP_(?:TAG_MOUSE_\w+|TAG_KEY_DOWN|KEY_PTR|KEY_LEN|M\w+_AT|MOUSE_BUTTON|MOUSE_CLICKS|MOUSE_END|LEFT|DOUBLE_MS) .*",
            PANE,
            re.M,
        )
    )
    + "\n"
    + re.search(r"enum[^{;]*\{[^}]*REGION_RAIL.*?\};", REGIONS, re.S).group()
    + "\n"
    + UI[
        UI.index("static const struct {\n    const char *key, *name;\n} COLOUR_PARTS") : UI.index(
            "#define NCOLOUR_PARTS"
        )
    ]
    + r"""
"""
    + OVERLAY[OVERLAY.index("#define OV_MAIN_SCOPE") : OVERLAY.index("static void *ov_auth_hook")]
    + r"""
"""
    + ("#define HEARD\n" if "edit_heard" in EDIT else "")
    + r"""
typedef int (*cp_event_cb)(void *window, uint8_t *event, void *app);
struct native_build { int none; };
static struct native_build some;
static const struct native_build *cp_events_b = &some;
static cp_event_cb cp_cbs[4];
static size_t cp_ncbs = 1;
static cp_event_cb cp_last;
static int oncord_tab;
static void *oncord_cp_orig_dispatch;
static int nitro_on = 1, colour_part_first, opened = -1, clicks, tab_got = -1;
static int bx_text_new = 1;
static unsigned sidebars_ended = 5;
static const void *parts_watch;
static float parts_seen[REGIONS][4], clicked[2];
static int parts_above;
static float parts_above_at[4];
static uint64_t window[4], other[4], app[1];
static float bx_zoomed(float px) { return px; }
static void colour_part_open(size_t part) { opened = (int)part; }
static int cp_listen(const struct native_build *b, cp_event_cb cb) { (void)b; cp_cbs[cp_ncbs++] = cb; return 0; }

// The pretend Discord: what's open in it, and what a frame draws
// small: Settings fill the window, so nothing is beside them. stuck: their X doesn't close them
static int settings, ringing, banner, small, stuck, drawing = 1;
static void sync_settings(void);
static void see_rows(void);
static int in_phoenix, releases;
static size_t lists = 1;
static void frame(int all);
static int every;   // ms between the frames something else asks for
static void palette_show(void) { if (drawing) frame(1); }
static void cp_click(void *w, void *a, const float at_[2]) {
    assert(w == window && a == app);
    memcpy(clicked, at_, 8);
    clicks++;
    assert(!in_phoenix);
    if (at_[0] == 8 && !small) settings = 0;
    else if (at_[0] == 1576 && at_[1] == 57 && !stuck) settings = 0;
    else if (at_[1] == 963) settings = 1;
    sync_settings();
}
"""
    + ENTITY
    + r"""
// Phoenix's count of who holds an entity: slot 1 is the state of Settings, 2 what draws the window
static uint64_t slots[3][2], counts[6] = {1, 9, 0, 4, 0, 3};
static uint64_t handle_of(int slot) { return (uint64_t)slot << 32 | (uint32_t)slots[slot][1]; }

// The state of Settings is new each time they open. When they close, nobody may read it any more
typedef void (*click_fn)(void *self, void *event, void *window, void *app);
enum { PAGE_CONNECTED_APPS = 19, PAGE_PHOENIX = 16, NTABS = 5 };
static uint8_t *state;
static uint8_t page_click[0x100];
static int page_click_opens = PAGE_CONNECTED_APPS, last_page = -1, our_page = PAGE_PHOENIX, page_is_ours, page_click_state = -1;
static uintptr_t oncord_page_byte;
static char *page_name;
static void go_to(void *self, void *a, void *b, void *c) {
    struct entity its;
    assert(a == window && b == app && !c && !in_phoenix);
    memcpy(&its, (uint8_t *)self + 8, sizeof its);
    if (entity_alive(&its)) *state = PAGE_CONNECTED_APPS;   // as Phoenix, which looks first
}
static click_fn page_click_call;
static void page_reset(void) { tab_got = oncord_tab, colour_part_first = 0; }
static void sync_settings(void) {
    if (settings == (state != NULL)) return;
    if (settings) {
        state = page_new();
        *state = 1;
        slots[1][0] = 1;
        return;
    }
    page_gone(state);
    state = NULL;
    slots[1][0] = 0, slots[1][1] += 2;
}
static void see_rows(void) {
    if (page_is_ours && *state != our_page) page_is_ours = 0;
    oncord_page_byte = (uintptr_t)state;
    last_page = *state;
    const uint64_t closure[3] = {1, handle_of(1), (uintptr_t)counts};
    memcpy(page_click, closure, sizeof closure);
    page_click_call = go_to, page_click_state = 8;
    assert(entity_alive(page_click + 8) && !entity_alive(page_click));
}
"""
    + "\n".join(
        function(SIDEBAR, name) for name in ("settings_alive", "name_page", "on_menu_click") if name + "(" in SIDEBAR
    )
    + "\n"
    + function(PAGE, "oncord_is_open")
    + r"""
enum ms_kind { MS_DOWN, MS_MOVE, MS_UP };
struct ms_event { enum ms_kind kind; };
static long long now = 1000, at_of[4];
static long long oncord_now_ms(void) { return now; }
static void (*later[4])(void);
static int rd_after(int ms, void (*fn)(void)) {
    int k = 0;
    while (k < 3 && later[k] && later[k] != fn) k++;
    if (later[k] != fn || now + ms < at_of[k]) at_of[k] = now + ms;
    later[k] = fn;
    return 0;
}
static void wait(int ms) {
    sync_settings();
    while (ms--) {
        now++;
        if (every && now % every == 0) frame(0);
        for (int k = 0; k < 4; k++) {
            void (*fn)(void) = later[k];
            if (!fn || now < at_of[k]) continue;
            later[k] = NULL;
            fn();
        }
    }
}
"""
    + re.sub(
        r"static void edit_ear\(.*?(?=// The release of a click)",
        "",
        EDIT[: EDIT.index("static uint8_t *edit_box")],
        flags=re.S,
    )
    # what it draws is left out
    + LIST_CB[: LIST_CB.index("    if ((edit_now != EDIT_PICK && !tell) || !cx) return;")]
    + "}\n"
    + EDIT[EDIT.index("// After the plugins") :]
    + r"""
static void place(int region, float x, float y, float w, float h) { memcpy(parts_seen[region], (float[]){x, y, w, h}, 16); }
// Phoenix's own list, then what the plugins add, a picture that is loading at its start and the notices at its end
static void *phoenix(void *sret, void *a, void *b, uintptr_t scope, void *w, void **cx) {
    (void)a, (void)b, (void)scope, (void)w, (void)cx;
    ((struct ov_vec *)sret)->len = lists;
    return sret;
}
static int loading, shown;
static void loading_cb(struct ov_vec *v, void *w, void **cx) {
    (void)w, (void)cx;
    v->len += (size_t)loading;
}
"""
    + NOTICES[NOTICES.index("struct ian_notice {") : NOTICES.index("// What covers the workspace")].replace(
        "IAN_KEEP", "16"
    )
    + "enum { IAN_FREE, IAN_OURS, IAN_COVERED };\n#define IAN_FRESH_MS 1500\n#define IAN_SHOWN 3\n"
    + "static int ian_place, ian_gave_up = 1;\nstatic long long ian_settings_at, ian_ran_at;\n"
    + "static void ian_say_active(int pid) { (void)pid; }\nstatic int getpid(void) { return 1; }\n"
    + "\n".join(function(NOTICES, name) for name in ("ian_go", "ian_run", "ian_expire"))
    + r"""
static int ian_frame(long long at_) {
    ian_expire(at_);
    for (int i = 0; i < ian_n; i++)
        if (!ian_q[i].since) ian_q[i].since = at_;
    return ian_n ? 0 : -1;
}
"""
    + DRAW[: DRAW.index("    uint32_t rgba")]
    + r"""
    shown = ian_n;
    v->len++;
}
static void notices_cb(struct ov_vec *v, void *w, void **cx) {
    (void)w;
    shown = 0;
    if (settings) ian_place = IAN_OURS, ian_settings_at = now;   // on oncord's page
    ian_draw(v, cx);
}
static void note(void) { ian_q[ian_n++] = (struct ian_notice){"title", "text", 0, 5000}; }
static void frame(int all) {
    struct ov_vec v = {0};
    void *cx[4] = {app, (void *)(uintptr_t)handle_of(2), counts, NULL};
    sync_settings();
    ov_overlays_hook(&v, NULL, NULL, OV_MAIN_SCOPE, window, cx);
    if (settings && all) sidebars_ended++, see_rows();   // otherwise it can be one that Phoenix kept
    if (parts_watch != window || !all) return;
    if (ringing) parts_above = 1, memcpy(parts_above_at, (float[]){684, 343, 232, 267}, 16);
    place(REGION_SIDEBAR, 73, 33, 302, 967);
    place(REGION_MAIN, 375, 33, 1225, 967);
    place(REGION_MEMBERS, 1335, 82, 265, 918);
    if (!banner) place(REGION_PANEL, 8, 934, 359, 58);
}
static uint64_t count = 1;
// What Phoenix does with an event: the button, and where the mouse is
static float phoenix_mouse[2];
static void phoenix_event(void *w, void *event, void *a) {
    const uint8_t *e = event;
    assert(a == app && !in_phoenix);
    if (w != window) return;
    uint32_t tag;
    float at_[2];
    memcpy(&tag, e, 4);
    memcpy(at_, e + (tag == CP_TAG_MOUSE_MOVE ? CP_MOVE_AT : CP_MOUSE_AT), 8);
    memcpy(phoenix_mouse, at_, 8);
    int button = settings && at_[0] == 632 && at_[1] == 354 && oncord_tab == TAB_THEMES;
#ifdef HEARD
    if (tag == CP_TAG_MOUSE_DOWN && button) edit_heard(0, &(struct ms_event){MS_DOWN});
#endif
    if (tag != CP_TAG_MOUSE_UP) return;
    releases++;
    in_phoenix = 1;
    if (button) edit_start();
    in_phoenix = 0;
}
static void *oncord_cp_orig_dispatch = (void *)phoenix_event;
static int event(void *w, uint32_t tag, float x, float y) {
    uint8_t e[0x40] = {0};
    sync_settings();
    float p[2] = {x, y};
    memcpy(e, &tag, 4);
    memcpy(e + (tag == CP_TAG_MOUSE_MOVE ? CP_MOVE_AT : CP_MOUSE_AT), p, 8);
    if (tag != CP_TAG_MOUSE_MOVE) {
        e[CP_MOUSE_BUTTON] = CP_LEFT;
        memcpy(e + CP_MOUSE_CLICKS, &count, 8);
    }
    int took = edit_event(w, e, app);
    if (took) return took;
    if (!cp_last || !cp_last(w, e, app)) phoenix_event(w, e, app);   // each event once, whoever gives it to Phoenix
    return 0;
}
static int mouse(uint32_t tag, float x, float y) { return event(window, tag, x, y); }
static int key(const char *name) {
    uint8_t e[0x60] = {0};
    uint32_t tag = CP_TAG_KEY_DOWN;
    size_t n = strlen(name);
    memcpy(e, &tag, 4);
    memcpy(e + CP_KEY_PTR, &name, 8);
    memcpy(e + CP_KEY_LEN, &n, 8);
    return edit_event(window, e, app);
}
// both halves taken?
static int click(float x, float y) {
    int down = mouse(CP_TAG_MOUSE_DOWN, x, y), up = mouse(CP_TAG_MOUSE_UP, x, y);
    assert(down == up);
    return down;
}
static void start(void) {
    wait(2000);
    settings = 0, sync_settings();
    settings = 1, sync_settings();   // the user goes to the Themes page
    see_rows();
    uint64_t themes = TAB_THEMES;
    on_menu_click(&themes, window, app, NULL);
    assert(*state == our_page && oncord_is_open());
    clicks = 0, opened = tab_got = -1, colour_part_first = 0, count = 1;
    mouse(CP_TAG_MOUSE_MOVE, 632, 354);
    releases = 0;
    assert(!mouse(CP_TAG_MOUSE_DOWN, 632, 354) && !mouse(CP_TAG_MOUSE_UP, 632, 354) && releases == 1);
}
static void begin(void) {
    // the mouse rests after the click
    start();
    assert(clicks == 1 && clicked[0] == 1576 && clicked[1] == 57 && phoenix_mouse[0] == 632 && phoenix_mouse[1] == 354);
    wait(100);
    assert(edit_now == EDIT_PICK && parts_watch == window && edit_over == REGION_MAIN);
}
// The last frame wasn't drawn from scratch, and no other came for a while
static void still(void) {
    frame(0);
    drawing = 0;
    wait(EDIT_KNOWN_MS);
    drawing = 1;
}
int main(void) {
    counts[4] = (uintptr_t)slots;
    slots[1][1] = slots[2][1] = 1, slots[2][0] = 1;
    float size[2] = {1600, 1000};
    memcpy((uint8_t *)window + WINDOW_SIZE, size, 8);
    memcpy((uint8_t *)other + WINDOW_SIZE, size, 8);
    ov_orig = phoenix;
    ov_list_cbs[ov_nlist++] = loading_cb;
    ov_list_cbs[ov_nlist++] = notices_cb;
    install_edit();
    assert(edit_can && cp_cbs[0] == edit_event && !cp_cbs[1] && ov_nlist == 3);
    // nothing is taken while nobody edits
    assert(!click(900, 500) && !key("escape") && !clicks);

    begin();
    static const struct { float x, y; int region, part; } at_[] = {
        {30, 500, REGION_RAIL, 0}, {200, 500, REGION_SIDEBAR, 1}, {200, 960, REGION_PANEL, 2}, {20, 960, REGION_PANEL, 2},
        {900, 500, REGION_MAIN, 3}, {900, 40, REGION_MAIN, 3}, {1400, 500, REGION_MEMBERS, 4}, {900, 10, -1, -1},
    };
    for (size_t i = 0; i < sizeof at_ / sizeof *at_; i++) {
        assert(!mouse(CP_TAG_MOUSE_MOVE, at_[i].x, at_[i].y) && edit_over == at_[i].region);
        assert(at_[i].region < 0 || EDIT_PARTS[at_[i].region] == at_[i].part);
    }
    assert(!strcmp(COLOUR_PARTS[EDIT_PARTS[REGION_THREAD]].key, "threads") && !strcmp(COLOUR_PARTS[EDIT_PARTS[REGION_PANEL]].key, "account"));
    // no key gets into the message box, and a click on nothing chooses nothing
    assert(key("a") == CP_SWALLOW && click(900, 10) == CP_TAKE && opened == -1 && clicks == 1);
    wait(5);

    // a click opens Settings by the gear, then the page once they are drawn, without another event
    assert(click(1400, 500) == CP_TAKE && opened == 4 && clicks == 2 && clicked[0] == 338 && clicked[1] == 963);
    assert(!parts_watch && tab_got == -1);
    wait(20);
    assert(tab_got == TAB_THEMES && colour_part_first == 1 && edit_now == EDIT_OFF);

    // a pick while Settings still fade out isn't one
    small = stuck = 1;   // they stay for now
    start();
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    for (int i = 0; i < 6; i++) {
        wait(100);
        assert(click(900, 500) == CP_TAKE && opened == -1 && tab_got == -1 && clicks == 1);
    }
    settings = small = stuck = 0;
    wait(100);
    assert(edit_now == EDIT_PICK && click(900, 500) == CP_TAKE && opened == 3 && clicks == 2);
    // closed again before the page came: nothing touches them
    settings = 0;
    wait(EDIT_OPENING_MS + 500);
    assert(tab_got == -1 && edit_now == EDIT_TELL);
    wait(EDIT_TELL_MS + 500);
    assert(edit_now == EDIT_OFF);
    begin();
    click(900, 500);
    assert(edit_now == EDIT_OPEN && !key("escape") && edit_now == EDIT_OFF);
    wait(100);
    assert(tab_got == -1 && colour_part_first == 2);

    // another window: its clicks are its own, and ours never go there
    begin();
    for (count = 1; count < 3; count++)
        assert(!event(other, CP_TAG_MOUSE_MOVE, 900, 500) && !event(other, CP_TAG_MOUSE_DOWN, 900, 500) && !event(other, CP_TAG_MOUSE_UP, 900, 500));
    assert(clicks == 1 && opened == -1 && edit_now == EDIT_PICK);
    count = 1;
    key("escape");
    // the button pressed by a key: the next event of that window
    settings = 1, clicks = 0;
    edit_start();
    assert(!event(other, CP_TAG_MOUSE_MOVE, 1, 1) && !clicks && edit_now == EDIT_CLOSE);
    assert(!mouse(CP_TAG_MOUSE_MOVE, 500, 500) && clicks == 1 && clicked[0] == 1576 && edit_now == EDIT_WAIT);
    key("escape");

    // a call rings, or a window opens: the clicks are Discord's again at once
    begin();
    ringing = 1;
    frame(1);
    assert(!click(763, 566) && edit_now == EDIT_OFF && opened == -1);
    ringing = 0;
    begin();
    ringing = 1;
    frame(1);
    wait(550);   // also without a click
    assert(edit_now == EDIT_OFF);
    ringing = 0;
    begin();
    lists = 2;
    frame(1);
    wait(5);
    assert(edit_now == EDIT_OFF);
    lists = 1;

    // a click that was still meant for a part doesn't reach what's under it. One on the call does
    begin();
    ringing = 1;
    frame(1);
    assert(mouse(CP_TAG_MOUSE_DOWN, 200, 500) == CP_TAKE && edit_now == EDIT_OFF && mouse(CP_TAG_MOUSE_UP, 200, 500) == CP_TAKE);
    assert(click(200, 500) == CP_TAKE && !click(763, 566) && !click(840, 566) && opened == -1);
    wait(EDIT_AIMED_MS);
    assert(!click(200, 500));
    ringing = 0;
    begin();
    ringing = 1;
    frame(1);
    wait(200);   // editing has ended by itself before the click
    assert(edit_now == EDIT_OFF && click(200, 500) == CP_TAKE && !click(763, 566));
    ringing = 0;
    // Esc is meant: the next click is Discord's
    begin();
    assert(key("escape") == CP_TAKE && !click(200, 500));

    // oncord's own notices and a picture that is loading don't end it, and no notice is lost or shorter
    begin();
    loading = 1;
    note();
    for (int i = 0; i < 80; i++) {
        wait(100);
        frame(1);
        assert(edit_now == EDIT_PICK && !shown && !parts_above);
    }
    loading = 0;
    wait(100);
    assert(click(900, 500) == CP_TAKE && opened == 3);
    wait(100);
    assert(edit_now == EDIT_OFF && settings);
    settings = 0;
    wait(1600);
    frame(1);
    assert(shown == 1);
    wait(4000);
    frame(1);
    assert(shown == 1);   // still there when Start Editing is clicked
    begin();
    for (int i = 0; i < 40; i++) {
        wait(200);
        frame(1);
        assert(edit_now == EDIT_PICK && !shown);
    }
    assert(ian_n == 1 && key("escape") == CP_TAKE);
    frame(1);
    assert(shown == 1);
    wait(5100);
    frame(1);
    assert(!shown && !ian_n);

    // double clicks: on Start Editing, and on a part
    start();
    count = 2;
    assert(click(632, 354) == CP_TAKE);
    count = 1;
    mouse(CP_TAG_MOUSE_MOVE, 500, 500);
    wait(100);
    assert(edit_now == EDIT_PICK && clicks == 1 && click(900, 500) == CP_TAKE && clicks == 2);
    count = 2;
    wait(50);
    assert(edit_now == EDIT_OFF && click(900, 500) == CP_TAKE && settings && tab_got == TAB_THEMES);
    wait(100);
    assert(click(900, 500) == CP_TAKE);
    wait(CP_DOUBLE_MS);
    assert(!click(900, 500));
    // Esc between a press and its release
    begin();
    assert(mouse(CP_TAG_MOUSE_DOWN, 900, 500) == CP_TAKE && key("escape") == CP_TAKE && mouse(CP_TAG_MOUSE_UP, 900, 500) == CP_TAKE);
    assert(edit_now == EDIT_OFF && !click(900, 500) && opened == -1);

    // a banner took the gear's place: no click, the hint says what to do
    begin();
    banner = 1;
    wait(600);   // the next look at everything
    frame(1);
    wait(600);
    assert(click(900, 500) == CP_TAKE && clicks == 1 && opened == 3 && colour_part_first == 2 && edit_now == EDIT_TELL);
    assert(!click(900, 500));   // nothing is taken now
    settings = 1;
    frame(1);
    wait(5);
    assert(edit_now == EDIT_OFF && tab_got == -1);
    // the last frame drawn from scratch is long ago: ask for one first
    begin();
    still();
    assert(mouse(CP_TAG_MOUSE_DOWN, 900, 500) == CP_TAKE && mouse(CP_TAG_MOUSE_UP, 900, 500) == CP_TAKE && clicks == 1 && edit_now == EDIT_GO);
    wait(5);
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    assert(clicks == 1 && edit_now == EDIT_TELL);
    banner = 0;
    begin();
    still();
    click(900, 500);
    wait(5);
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    assert(clicks == 2 && clicked[1] == 963 && edit_now == EDIT_OPEN);
    // no frame comes any more
    begin();
    still();
    drawing = 0;
    click(900, 500);
    wait(EDIT_GEAR_MS + 600);
    assert(clicks == 1 && edit_now == EDIT_TELL);
    drawing = 1;


    // a cat runs after the mouse, or a video plays: most frames aren't drawn from scratch
    for (every = 16; every <= 80; every += 8)
        for (int k = 0; k < 90; k += 7) {
            begin();
            wait(300 + k);
            mouse(CP_TAG_MOUSE_MOVE, 910, 510);
            wait(k % 4 * 20);
            assert(mouse(CP_TAG_MOUSE_DOWN, 900, 500) == CP_TAKE);
            wait(k % 3 * 40);
            assert(mouse(CP_TAG_MOUSE_UP, 900, 500) == CP_TAKE);
            assert(clicks == 2 && clicked[0] == 338 && clicked[1] == 963 && edit_now == EDIT_OPEN);
            wait(100);
            assert(tab_got == TAB_THEMES && edit_now == EDIT_OFF);
        }
    // what just covered the gear counts, whoever asked for the frame
    begin();
    wait(200);
    assert(mouse(CP_TAG_MOUSE_DOWN, 900, 500) == CP_TAKE);
    ringing = 1;
    frame(0);
    parts_above = 1;
    mouse(CP_TAG_MOUSE_UP, 900, 500);
    assert(clicks == 1);
    ringing = every = 0;
    key("escape");
    wait(1000);

    // Esc
    begin();
    assert(key("escape") == CP_TAKE && edit_now == EDIT_OFF && !parts_watch && !click(900, 500));

    // Settings fill a small window
    small = 1;
    begin();
    assert(key("escape") == CP_TAKE);
    small = 0;
    // the X didn't close them: beside them, with the next event. Still there: no editing
    stuck = 1;
    start();
    wait(EDIT_CLOSING_MS - 100);
    assert(!mouse(CP_TAG_MOUSE_MOVE, 900, 501) && clicks == 1);
    wait(200);
    mouse(CP_TAG_MOUSE_MOVE, 900, 502);
    assert(clicks == 2 && clicked[0] == 8 && clicked[1] == 500);
    wait(100);
    assert(edit_now == EDIT_PICK && key("escape") == CP_TAKE);
    small = 1;
    start();
    wait(EDIT_CLOSING_MS + 100);
    mouse(CP_TAG_MOUSE_MOVE, 900, 502);
    wait(EDIT_CLOSING_MS + 100);
    assert(edit_now == EDIT_OFF && clicks == 2 && opened == -1);
    // it has given up and the page is still there: the first click may be meant for a part
    assert(click(200, 500) == CP_TAKE && !click(200, 500));
    // nothing moves, so there's no second click: the same
    start();
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    wait(EDIT_CLOSING_MS + EDIT_OPENING_MS + 1000);
    assert(edit_now == EDIT_OFF && clicks == 1 && click(200, 500) == CP_TAKE && !click(200, 500));
    // later it's the page's
    start();
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    wait(EDIT_CLOSING_MS + EDIT_OPENING_MS + EDIT_STOPPED_MS + 1000);
    assert(edit_now == EDIT_OFF && !click(200, 500));
    // a busy PC: no frame for seconds. All clicks are taken until one tells that Settings are gone
    small = stuck = 0;
    start();
    drawing = 0;
    mouse(CP_TAG_MOUSE_MOVE, 900, 500);
    for (int i = 0; i < 12; i++) {
        wait(600);
        assert(edit_now == EDIT_WAIT && click(200, 500) == CP_TAKE && opened == -1);
    }
    drawing = 1;
    wait(600);
    assert(edit_now == EDIT_PICK && clicks == 1 && key("escape") == CP_TAKE);

    // the window is gone while choosing: the notices don't wait for ever
    small = 0;
    begin();
    struct ov_vec v = {0};
    note();
    ov_overlays_hook(&v, NULL, NULL, OV_MAIN_SCOPE, window, NULL);
    assert(!shown);
    ov_overlays_hook(&v, NULL, NULL, OV_MAIN_SCOPE, other, NULL);
    ov_overlays_hook(&v, NULL, NULL, OV_MAIN_SCOPE, other, NULL);
    assert(shown == 1 && key("escape") == CP_TAKE);

    // Settings opened and closed: what they left behind isn't read, by no event and at no time after
    for (int i = 0; i < 20; i++) {
        start();
        key("escape");
        settings = 0;
        for (int k = 0; k < 4; k++) {
            const float x = k == 3 ? 632 : 200 + 300 * (float)k;   // also where the button was
            mouse(CP_TAG_MOUSE_MOVE, x, 354);
            assert(!click(x, 354) && !key("a") && !key("escape") && edit_now == EDIT_OFF);
            wait(k * 200);
            frame(k & 1);
        }
        assert(clicks == 1);
    }
    // pressed on the button, let go elsewhere or in another window: nobody edits. And the other way round
    start(), key("escape");
    settings = 0, sync_settings(), settings = 1, sync_settings(), see_rows();
    clicks = 0;
    mouse(CP_TAG_MOUSE_DOWN, 632, 354), mouse(CP_TAG_MOUSE_UP, 900, 354);
    mouse(CP_TAG_MOUSE_DOWN, 632, 354), event(other, CP_TAG_MOUSE_UP, 632, 354);
    mouse(CP_TAG_MOUSE_DOWN, 900, 354), releases = 0, mouse(CP_TAG_MOUSE_UP, 900, 354);
    assert(edit_now == EDIT_OFF && !clicks && releases == 1);
    // they close between their first frame and our click on the row
    begin();
    assert(click(900, 500) == CP_TAKE && edit_now == EDIT_OPEN && settings);
    rd_after(1, edit_step);
    frame(1);
    settings = 0, sync_settings();
    wait(20);
    assert(edit_now == EDIT_OFF && tab_got == -1);

    // clicks that come before Settings are there, and keys: none gets to what they will cover
    begin();
    drawing = 0;
    assert(click(900, 500) == CP_TAKE && edit_now == EDIT_OPEN && clicks == 2);
    assert(click(1400, 500) == CP_TAKE && click(1400, 500) == CP_TAKE && edit_now == EDIT_OPEN);
    drawing = 1;
    wait(600);
    assert(tab_got == TAB_THEMES && edit_now == EDIT_OFF);
    // Settings are drawn once more though the last frame was without them: they still fade out
    begin();
    settings = 1, sync_settings();
    frame(1);
    wait(60);
    assert(edit_now == EDIT_WAIT && click(1400, 500) == CP_TAKE && opened == -1);
    settings = 0;
    wait(200);
    assert(edit_now == EDIT_PICK);
    // somebody opened them much later: the first click may still be meant for a part
    wait(3000);
    settings = 1, sync_settings();
    frame(1);
    wait(60);
    assert(edit_now == EDIT_OFF && click(1400, 500) == CP_TAKE && opened == -1);
    settings = 0;

    // the window is closed in the middle, at each step
    for (int step = 0; step < 4; step++) {
        slots[2][0] = 1;
        start();
        if (step) wait(100);
        if (step >= 2) click(900, 500);
        if (step == 3) frame(1);
        clicks = 0, tab_got = -1;
        settings = 0, sync_settings();
        slots[2][0] = 0, slots[2][1] += 2;
        drawing = 0;
        wait(step ? 600 : EDIT_BUSY_MS + EDIT_OPENING_MS + 2000);
        assert(edit_now == EDIT_OFF && !clicks && tab_got == -1);
        for (int k = 0; k < 4; k++) assert(!later[k]);
        drawing = 1;
        assert(!event(other, CP_TAG_MOUSE_DOWN, 1400, 500) && !event(other, CP_TAG_MOUSE_UP, 1400, 500));
    }
    slots[2][0] = 1;
    begin();
    key("escape");

    // nothing runs once it's over
    wait(1000);
    for (int k = 0; k < 4; k++) assert(!later[k]);
    return 0;
}
"""
)
print("editing by a click ok")
