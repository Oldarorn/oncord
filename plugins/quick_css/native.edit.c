// SPDX-License-Identifier: GPL-3.0-or-later
// "Start Editing" on the Themes page: Settings close, a click on a part of Discord opens them again on
// the Themes page, with that part's own settings on top.

// Phoenix has no call we could use to open or close Settings, so oncord clicks where a person would: on
// the X that Settings have where they fill a small Discord window, which is beside them in a bigger one,
// and on the gear in your account panel. Only in the window the button was clicked in, and only while an
// event of that window runs. The mouse may rest after the click on the button, so its release is that
// event: Phoenix gets it first, and is given our click right after it, as if two had come.
// The gear is clicked if a frame just before had it and nothing lay over it. Else no click:
// the user opens Settings, and the part is on top of the page there.
//
// Settings count sidebars_ended up when they are drawn (ui/sidebar.c), but not in each frame. So
// edit_ask() has everything drawn anew, and that frame tells for sure. A cat, a GIF or a video makes other
// frames after it all the time, so what it told counts for a moment longer.
#if defined(HAVE_THEME_START) && defined(HAVE_PAINT_QUAD_START) && (NATIVE_LINUX || NATIVE_WINDOWS || NATIVE_MAC)
#include "../../preload/native/chat_pane.h"
#include "../../preload/native/dialog.h"
#include "../../preload/native/mouse.h"

#define EDIT_BESIDE 8         // px from the window's left edge: Settings leave more free on each side
#define EDIT_X 24             // px at 100 % zoom from the window's right edge to the X. Beside Settings 40 are free
#define EDIT_X_TOP 57         // and from its top
#define EDIT_GEAR 29          // px at 100 % zoom from your account panel's right and lower edge to the gear's middle
#define EDIT_CLOSING_MS 900   // Settings fade out in less
#define EDIT_BUSY_MS 15000    // a frame can take seconds on a busy PC
#define EDIT_STOPPED_MS 3000  // after giving up with Settings still open: the first click may be meant for a part
#define EDIT_GEAR_MS 1000     // how long a click on a part waits for a frame that shows the gear
#define EDIT_OPENING_MS 4000
#define EDIT_TELL_MS 10000
#define EDIT_AIMED_MS 700     // after something of Discord's ended it: a click that was still meant for a part
#define EDIT_KNOWN_MS 1000    // how long a frame drawn from scratch counts when others came after it. Slow PCs need 300 ms and more for two
#define EDIT_AGAIN_MS 50      // between two frames we ask for
#define EDIT_LINE 0x5865f2ff

static int edit_can;
static enum {
    EDIT_OFF,
    EDIT_CLOSE,   // the page's button runs in the middle of an event: right after it
    EDIT_WAIT,    // Settings fade out
    EDIT_PICK,
    EDIT_GO,      // a part is chosen, the gear comes next
    EDIT_OPEN,    // the gear was clicked, the Themes page comes when Settings are there
    EDIT_TELL,    // no gear to click: the user opens Settings
} edit_now;
static long long edit_sure_at;                     // when the last such frame began, 0: it had Settings
static long long edit_since, edit_asked_at, edit_twice_until, edit_aimed_until, edit_beside_at, edit_stopped_at;
static void *edit_last, *edit_window, *edit_app;   // the last event's window, and the one being edited in
static struct entity edit_view;                    // what draws that window, and is gone when it is closed
static int edit_on_button;                         // the last press was on Start Editing
static float edit_mouse[2];
static uint8_t edit_moved[CP_MOUSE_END] __attribute__((aligned(16)));   // the last move without a button held
static int edit_pressed;
static int edit_held;                              // we took a press, so its release is ours too
static int edit_tried, edit_beside, edit_over = -1;   // Settings are still open: click beside them, too
static int edit_asked, edit_sure;                  // sure: the last frame was drawn from scratch
static unsigned edit_sidebars;                     // sidebars_ended when the last frame began
static size_t edit_lists;                          // the fewest windows and popovers while choosing

// Each region's place in COLOUR_PARTS (ui/colours.c)
static const uint8_t EDIT_PARTS[REGIONS] = {
    [REGION_RAIL] = 0,
    [REGION_SIDEBAR] = 1,
    [REGION_PANEL] = 2,
    [REGION_MAIN] = 3,
    [REGION_HEADER] = 3,
    [REGION_MEMBERS] = 4,
    [REGION_THREAD] = 5,
};

static void edit_step(void);
static void edit_late(void);

static void edit_to(int state) {
    LOG("QuickCSS: editing, step %d\n", state);
    edit_now = state;
    edit_since = oncord_now_ms();
    edit_over = -1;
    edit_sure = 0;
    edit_lists = SIZE_MAX;
    ov_quiet = state != EDIT_OFF && state != EDIT_TELL;
    parts_watch = state >= EDIT_WAIT && state <= EDIT_GO ? edit_window : NULL;
    rd_after(1, state == EDIT_OFF || state == EDIT_TELL ? palette_show : edit_step);
    if (state != EDIT_OFF) rd_after(500, edit_late);
}

// A call rings, or a window opened: the clicks are Discord's again
static void edit_interrupted(void) {
    edit_to(EDIT_OFF);
    edit_aimed_until = edit_since + EDIT_AIMED_MS;
}

static void edit_ask(void) {
    edit_asked = 1;
    edit_asked_at = oncord_now_ms();
    palette_show();   // Windows draws in here
}

static void edit_start(void) {
    edit_window = edit_last;
    edit_twice_until = oncord_now_ms() + CP_DOUBLE_MS;
    edit_tried = edit_beside = 0;
    edit_view = (struct entity){0, 0};
    if (edit_window) edit_to(EDIT_CLOSE);
}

// In the last frame
static int edit_settings(void) { return sidebars_ended != edit_sidebars; }

static int edit_known(void) { return edit_sure || (edit_sure_at && oncord_now_ms() - edit_sure_at < EDIT_KNOWN_MS); }

static int edit_in(const float in[4], const float at_[2]) {
    return in[2] > 0 && at_[0] >= in[0] && at_[0] < in[0] + in[2] && at_[1] >= in[1] && at_[1] < in[1] + in[3];
}

// The region at this place, -1 if there's none. Smaller ones lie on the bigger ones
static int edit_region(const float at_[2]) {
    static const uint8_t order[] = {REGION_PANEL, REGION_MEMBERS, REGION_THREAD, REGION_SIDEBAR, REGION_MAIN};
    for (size_t i = 0; i < sizeof order; i++)
        if (edit_in(parts_seen[order[i]], at_)) return order[i];
    return at_[0] < parts_seen[REGION_SIDEBAR][0] ? REGION_RAIL : -1;
}

// Between frames, without an event: so no clicks from here
static void edit_step(void) {
    long long gone = oncord_now_ms() - edit_since;
    if (edit_view.id && !entity_alive(&edit_view)) {   // the window was closed
        edit_to(EDIT_OFF);
        edit_window = NULL;
        return;
    }
    if (edit_now == EDIT_WAIT) {
        if (!edit_sure && gone <= EDIT_BUSY_MS) edit_ask();
        else if (edit_sure && !edit_settings()) {
            edit_to(EDIT_PICK);
            edit_over = edit_region(edit_mouse);
        } else if (edit_sure && gone <= EDIT_CLOSING_MS) edit_sure = 0, rd_after(EDIT_AGAIN_MS, edit_step);
        else if (edit_sure && !edit_tried && (!edit_beside || oncord_now_ms() - edit_beside_at <= EDIT_OPENING_MS)) {
            if (!edit_beside) edit_beside = 1, edit_beside_at = oncord_now_ms();
        } else {
            LOG("QuickCSS: Settings are open, no editing\n");
            edit_to(EDIT_OFF);
            edit_stopped_at = edit_since;
        }
    } else if (edit_now == EDIT_PICK) {
        // still fading out after all, else somebody opened them: a click may be meant for a part
        if (edit_settings()) {
            int fading = gone <= EDIT_CLOSING_MS;
            edit_to(fading ? EDIT_WAIT : EDIT_OFF);
            if (!fading) edit_stopped_at = edit_since;
        } else if (parts_above) edit_interrupted();
        else if (!edit_sure) edit_ask();
    } else if (edit_now == EDIT_GO) {
        if (gone > EDIT_GEAR_MS) edit_to(EDIT_TELL);
        else if (!edit_sure) edit_ask();
    } else if (edit_now == EDIT_OPEN) {
        if (edit_settings()) {
            uint64_t tab = TAB_THEMES;
            edit_to(EDIT_OFF);
            // Only while they are surely there: the click was copied from their last frame. If it can't be told,
            // the user goes to the page. Their being there also means the window is
            if (settings_alive() == 1) on_menu_click(&tab, edit_window, edit_app, NULL);   // what Phoenix gives a row's click
            colour_part_first = 1;
        } else if (gone > EDIT_OPENING_MS) {
            LOG("QuickCSS: the gear didn't open Settings\n");
            edit_to(EDIT_TELL);
        } else if (!edit_sure) edit_ask();
    } else if (edit_now == EDIT_TELL && (edit_settings() || gone > EDIT_TELL_MS)) edit_to(EDIT_OFF);
}

// In case no frame comes
static void edit_late(void) {
    if (edit_now == EDIT_OFF) return;
    edit_step();
    if (edit_now != EDIT_OFF) rd_after(500, edit_late);
}

static void edit_go(void) {
    const float *panel = parts_seen[REGION_PANEL];
    if (!edit_known()) return;
    if (parts_above || edit_settings() || !(panel[2] > 0)) {
        edit_to(EDIT_TELL);
        return;
    }
    float gear[2] = {panel[0] + panel[2] - bx_zoomed(EDIT_GEAR), panel[1] + panel[3] - bx_zoomed(EDIT_GEAR)};
    edit_to(EDIT_OPEN);
    cp_click(edit_window, edit_app, gear);
}

static void edit_close(void *window, void *app) {
    float width;
    memcpy(&width, (uint8_t *)window + WINDOW_SIZE, sizeof width);
    edit_to(EDIT_WAIT);
    cp_click(window, app, (float[2]){width - bx_zoomed(EDIT_X), bx_zoomed(EDIT_X_TOP)});
}

static int edit_event(void *window, uint8_t *event, void *app) {
    uint32_t tag;
    memcpy(&tag, event, sizeof tag);
    edit_last = window;
    if (tag == CP_TAG_MOUSE_DOWN || tag == CP_TAG_MOUSE_UP) edit_pressed = tag == CP_TAG_MOUSE_DOWN;
    if (tag == CP_TAG_MOUSE_DOWN) edit_on_button = 0;   // edit_heard comes after this
    if (tag == CP_TAG_MOUSE_MOVE && !edit_pressed) memcpy(edit_moved, event, sizeof edit_moved);
    if (window != edit_window) return 0;
    edit_app = app;
    if (tag == CP_TAG_MOUSE_MOVE) memcpy(edit_mouse, event + CP_MOVE_AT, sizeof edit_mouse);
    if (tag == CP_TAG_MOUSE_DOWN) {
        uint64_t clicks;
        memcpy(&clicks, event + CP_MOUSE_CLICKS, sizeof clicks);
        int twice = clicks > 1 && (edit_now != EDIT_OFF || oncord_now_ms() < edit_twice_until);
        edit_held = twice ? 2 : 0;
        if (twice) return CP_TAKE;
        int stopped = edit_now == EDIT_OFF && edit_stopped_at && oncord_now_ms() - edit_stopped_at < EDIT_STOPPED_MS;
        edit_stopped_at = 0;
        if (stopped) {
            edit_held = 1;
            return CP_TAKE;
        }
        if (edit_now == EDIT_PICK && parts_above) edit_interrupted();
        // on the call it's the user's answer, beside it it was meant for a part
        if (edit_now == EDIT_OFF && oncord_now_ms() < edit_aimed_until) {
            float at_[2];
            memcpy(at_, event + CP_MOUSE_AT, sizeof at_);
            edit_held = !edit_in(parts_above_at, at_);
            return edit_held ? CP_TAKE : 0;
        }
    }
    int up = tag == CP_TAG_MOUSE_UP ? edit_held : 0;   // 1: of a press on a part, 2: of a second click
    if (tag == CP_TAG_MOUSE_UP) edit_held = 0;
    if (edit_now == EDIT_OFF || edit_now == EDIT_TELL) return up ? CP_TAKE : 0;
    if (edit_now == EDIT_OPEN) {
        // Settings come at once: a press now was meant for what they will cover, and could close them again
        if (tag == CP_TAG_MOUSE_DOWN) edit_held = 1;
        if (tag == CP_TAG_KEY_DOWN) edit_to(EDIT_OFF);
        return up || tag == CP_TAG_MOUSE_DOWN ? CP_TAKE : 0;
    }
    if (tag == CP_TAG_KEY_DOWN) {
        size_t n = *(const size_t *)(event + CP_KEY_LEN);
        if (n != 6 || memcmp(*(const char *const *)(event + CP_KEY_PTR), "escape", 6)) return CP_SWALLOW;
        edit_to(EDIT_OFF);
        return CP_TAKE;
    }
    if (edit_now == EDIT_PICK && parts_above) {
        edit_interrupted();
        return up ? CP_TAKE : 0;
    }
    if (tag == CP_TAG_MOUSE_DOWN) {
        edit_held = 1;
        if (edit_now == EDIT_PICK && !edit_sure) rd_after(1, edit_step);
        return CP_TAKE;
    }
    float at_[2], size[2];
    memcpy(at_, event + (tag == CP_TAG_MOUSE_MOVE ? CP_MOVE_AT : CP_MOUSE_AT), sizeof at_);
    memcpy(size, (uint8_t *)window + WINDOW_SIZE, sizeof size);
    if (edit_now == EDIT_CLOSE) {
        edit_close(window, app);
    } else if (edit_now == EDIT_WAIT && edit_beside) {
        edit_beside = 0;
        edit_tried = 1;
        edit_to(EDIT_WAIT);
        cp_click(window, app, (float[2]){EDIT_BESIDE, size[1] / 2});
    } else if (edit_now == EDIT_PICK && tag == CP_TAG_MOUSE_MOVE) {
        int over = edit_region(at_);
        if (over != edit_over) {
            edit_over = over;
            edit_sure = 0;
            rd_after(1, edit_step);
        }
    } else if (edit_now == EDIT_PICK && up == 1 && event[CP_MOUSE_BUTTON] == CP_LEFT) {
        int region = edit_region(at_), sure = edit_sure;
        if (region < 0) return CP_TAKE;
        colour_part_open(EDIT_PARTS[region]);
        colour_part_first = 2;
        edit_twice_until = oncord_now_ms() + CP_DOUBLE_MS;
        edit_to(EDIT_GO);
        edit_sure = sure;   // still the last frame
        edit_go();
    } else if (edit_now == EDIT_GO) edit_go();
    return up ? CP_TAKE : 0;
}

// A clear box over the button hears each press on it, from the frame that is on the screen
static void edit_heard(int which, const struct ms_event *e) {
    (void)which;
    if (e->kind == MS_DOWN) edit_on_button = 1;
}
static void edit_ear(bx_box box, int which) {
    uint8_t *s = bx_new(box);
    if (!s) return;
    cr_put(s, BX_SIZE, 2, 1);
    cr_put(s, BX_SIZE + 8, 2, 1);
    ms_listen(box, edit_heard, which);
}
static void *edit_button(void *button) {
    void *ear = ms_is_over && cr_node_style && bx_text_new ? NEW() : NULL;
    if (!ear) return button;   // then Settings close with the next event, not at once
    uint8_t *s = cr_node_style(&ear);
    s[CR_S_POSITION] = 1;
    for (int k = 0; k < 4; k++) cr_put(s, CR_S_INSET + 8 * (size_t)k, 0, 0);
    ms_node(ear, edit_ear, 0);
    return ADD_FIXED(ADD_FIXED(ROW(NEW()), button), ear);
}

// The release of a click on Start Editing. Nobody else took it: Phoenix gets a copy now, runs the button,
// and is done with it when that comes back. All other events go their usual way
static int edit_release(void *window, uint8_t *event, void *app) {
    uint32_t tag;
    memcpy(&tag, event, sizeof tag);
    if (tag != CP_TAG_MOUSE_UP || event[CP_MOUSE_BUTTON] != CP_LEFT || (edit_now != EDIT_OFF && edit_now != EDIT_TELL)) return 0;
    if (!edit_on_button) return 0;
    edit_on_button = 0;
    static uint8_t copy[0x100] __attribute__((aligned(16)));
    memcpy(copy, event, CP_MOUSE_END);
    ((void (*)(void *, void *, void *))oncord_cp_orig_dispatch)(window, copy, app);
    if (edit_now == EDIT_CLOSE && window == edit_window) {
        edit_app = app;
        memcpy(edit_mouse, event + CP_MOUSE_AT, sizeof edit_mouse);
        edit_close(window, app);
        // Phoenix takes the mouse to be where that click was, and would name the button there
        if (*(uint32_t *)(void *)edit_moved) {
            memset(copy, 0, sizeof copy);
            memcpy(copy, edit_moved, sizeof edit_moved);
            memcpy(copy + CP_MOVE_AT, edit_mouse, sizeof edit_mouse);
            ((void (*)(void *, void *, void *))oncord_cp_orig_dispatch)(window, copy, app);
        }
    }
    return CP_TAKE;
}

// A new frame of the window: what the last one told is old
// lists: how many windows and popovers of Phoenix's own lie over it
static void edit_frame(size_t lists) {
    long long now = oncord_now_ms();
    if (edit_settings()) edit_sure_at = 0;
    edit_sure = edit_asked;
    edit_asked = 0;
    edit_sidebars = sidebars_ended;
    if (edit_sure) {
        edit_sure_at = now;
        memset(parts_seen, 0, sizeof parts_seen);
        parts_above = 0;
        memset(parts_above_at, 0, sizeof parts_above_at);
    }
    if (edit_now == EDIT_PICK) {
        if (lists < edit_lists) edit_lists = lists;
        if (lists > edit_lists) parts_above = 1;
    }
    // Windows can draw a second frame for one we asked for: no endless asking
    int rest = edit_now == EDIT_PICK && !edit_sure && !edit_held && !parts_above;
    if (rest && now - edit_asked_at < EDIT_AGAIN_MS / 2) return;
    rd_after(rest ? EDIT_AGAIN_MS : 1, edit_step);
}

static uint8_t *edit_box(uint8_t *box, float x, float y, float w) {
    memset(box, 0, sizeof(bx_box));
    uint8_t *s = bx_row(box, 0);
    if (!s) return NULL;
    s[DL_S_POSITION] = 1;
    cr_put(s, DL_S_INSET, 0, y);
    cr_put(s, DL_S_INSET + 24, 0, x);
    cr_put(s, DL_S_SIZE, 0, w);
    return s;
}

// A line around the part under the mouse, and what to do
static void edit_list_cb(struct ov_vec *v, void *window, void **cx) {
    if (window != edit_window) ov_quiet = 0;   // Discord made a new window
    if (edit_now == EDIT_OFF || window != edit_window) return;
    if (cx && entity_alive(cx + 1)) memcpy(&edit_view, cx + 1, sizeof edit_view);
    int tell = edit_now == EDIT_TELL, over = edit_now == EDIT_PICK ? edit_over : -1;
    float in[4];
    if (over == REGION_RAIL) memcpy(in, (float[4]){0, 0, parts_seen[REGION_SIDEBAR][0], 0}, sizeof in);
    else if (over >= 0) memcpy(in, parts_seen[over], sizeof in);
    edit_frame(ov_theirs);
    if ((edit_now != EDIT_PICK && !tell) || !cx) return;
    static bx_box box, pill;
    bx_any any;
    float size[2];
    memcpy(size, (uint8_t *)window + WINDOW_SIZE, sizeof size);
    if (over == REGION_RAIL) in[3] = size[1];
    if (over >= 0 && in[2] > 0) {
        uint8_t *s = edit_box(box, in[0], in[1], in[2]);
        if (!s) return;
        cr_put(s, DL_S_SIZE + 8, 0, in[3]);
        bx_fill(s, (EDIT_LINE & ~0xffu) | 0x30);
        bx_border(s, 2, EDIT_LINE);
        bx_done(box, any);
        if (dl_vec_push(v, any)) return;
    }
    uint8_t *s = edit_box(box, 0, bx_zoomed(48), size[0]);
    if (!s) return;
    s[DL_S_JUSTIFY] = 4;
    memset(pill, 0, sizeof pill);
    uint8_t *p = bx_row(pill, 8);
    if (!p) return;
    bx_fill(p, EDIT_LINE);
    bx_sides(p, BX_RADIUS, 8);
    bx_sides(p, BX_PADDING, 10);
    char line[96];
    long part = over < 0 ? -1 : colours_find(COLOUR_PARTS[EDIT_PARTS[over]].key);
    if (tell) snprintf(line, sizeof line, "Now open Settings, Themes.");
    else if (part >= 0) snprintf(line, sizeof line, "%s: click to change it. Esc stops.", state_ui()->set[part].label);
    else snprintf(line, sizeof line, "Click the part of Discord you want to change. Esc stops.");
    bx_text(pill, line, 3, 0xffffffff);
    bx_add(box, pill);
    bx_done(box, any);
    dl_vec_push(v, any);
}

// After the plugins, whose hooks it shares
static void install_edit(void) {
    edit_can = nitro_on && cp_events_b && bx_text_new && ov_orig && ov_nlist < OV_MAX_CBS && !cp_listen(cp_events_b, edit_event);
    if (edit_can) {
        ov_list_cbs[ov_nlist++] = edit_list_cb;
        // first: a click here isn't one for another plugin
        memmove(cp_cbs + 1, cp_cbs, (cp_ncbs - 1) * sizeof *cp_cbs);
        cp_cbs[0] = edit_event;
        cp_last = edit_release;
    }
    LOG("QuickCSS: %s\n", edit_can ? "a click can choose a part of Discord" : "no choosing of parts by a click in this version");
}
#else
static void install_edit(void) {}
#endif
