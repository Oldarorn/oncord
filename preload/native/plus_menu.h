// SPDX-License-Identifier: GPL-3.0-or-later
// Rows in the menu of the chat bar's "+". How to use it: docs/native-plugins.md, "The + menu".

// Phoenix makes that menu in one function and hands its finished rows to another, which every menu uses: ours go in
// there, but only while the first one runs. A plugin's table needs these rows (copy them from
// clip_upload/native.addr.h, which says how they were found): struct plus_at.
#ifndef ONCORD_PLUS_MENU_H
#define ONCORD_PLUS_MENU_H

#include "menu_entries.h"

#define PM_MAX 4
#define PM_PANE_CHANNEL 0x8         // ChatPaneView: its channel's id, if the u32 at 0 is 1

struct plus_at {
    int plus, rows, props, with_id, with_icon, grow;
};

struct plus_row {
    struct me_entry *entry;
    size_t place;                   // how many rows stay above it, 0 for all
    uint64_t what;                  // for `click`
};
// Says which row to show in this channel. 0 for none.
typedef int (*pm_fill_fn)(struct plus_row *row, const struct me_vec *rows, uint64_t channel, void **cx);
typedef void (*pm_click_fn)(uint64_t channel, uint64_t what);

static struct {
    const char *plugin;
    pm_fill_fn fill;
    pm_click_fn click;
} pm_items[PM_MAX];
static int pm_n;
static struct me_item_fns pm_fns;
static struct {
    const uint8_t *pane;            // the chat pane whose menu is being made, else NULL
    void **cx;
} pm_now;

typedef void *(*pm_plus_fn)(void *out, const uint8_t *pane, void **cx);
typedef void *(*pm_rows_fn)(struct me_vec *rows);
static pm_plus_fn pm_orig_plus;
static pm_rows_fn pm_orig_rows;

static void pm_clicked(struct me_click *d, void *menu, void *window, void **cx) {
    (void)menu;
    (void)window;
    (void)cx;
    if (native_on(d->plugin)) pm_items[d->kind].click(d->a, d->b);
}

static const struct {
    void *drop;
    size_t size, align;
    void *call_once, *call_mut, *call;
} PM_VTABLE = {NULL, sizeof(struct me_click), _Alignof(struct me_click), (void *)pm_clicked, (void *)pm_clicked,
    (void *)pm_clicked};

static void pm_add_row(struct me_vec *rows, int i, uint64_t channel, void **cx) {
    struct plus_row row = {0};
    buf item;
    if (!native_on(pm_items[i].plugin) || !pm_items[i].fill(&row, rows, channel, cx)) return;
    struct me_entry *e = row.entry;
    size_t before = rows->len;
    if (e->icon == 0xffff && icon_list() && icon_list()[0]) e->icon = icon_named(e->icon_name, 0xffff);
    if (!me_menu_item(item, &pm_fns, e, e->plugin, channel, row.what)) return;
    struct me_rc *rc = ((struct me_rc **)(item + ME_CLICK_AT))[0];
    rc->d.kind = i;
    ((const void **)(item + ME_CLICK_AT))[1] = &PM_VTABLE;
    me_push(rows, item, ME_ITEM, pm_fns.grow);
    if (row.place) me_move(rows, before, row.place, ME_ITEM);
}

static void *pm_rows(struct me_vec *rows) {
    const uint8_t *pane = pm_now.pane;
    pm_now.pane = NULL;
    uint64_t channel = 0;
    if (pane && *(const uint32_t *)pane == 1) memcpy(&channel, pane + PM_PANE_CHANNEL, sizeof channel);
    if (channel && rows->len)
        for (int i = 0; i < pm_n; i++) pm_add_row(rows, i, channel, pm_now.cx);
    return pm_orig_rows(rows);
}

static void *pm_plus_hook(void *out, const uint8_t *pane, void **cx) {
    pm_now.pane = pane, pm_now.cx = cx;
    void *r = CALL_OUT(pm_orig_plus, out, pane, cx);
    pm_now.pane = NULL;
    return r;
}

#if NATIVE_MAC
// arm64: the menu gets `out` in x8; the thunk makes it the first argument
__asm__(
    ".text\n"
    ".p2align 2\n"
    ".private_extern _oncord_pm_plus_thunk\n"
    "_oncord_pm_plus_thunk:\n"
    "    mov x2, x1\n"
    "    mov x1, x0\n"
    "    mov x0, x8\n"
    "    b _oncord_pm_plus\n");
void oncord_pm_plus_thunk(void);
__attribute__((used, visibility("hidden"))) void *oncord_pm_plus(void *out, const uint8_t *pane, void **cx) {
    return pm_plus_hook(out, pane, cx);
}
#define PM_PLUS_DETOUR ((void *)oncord_pm_plus_thunk)
#else
#define PM_PLUS_DETOUR ((void *)pm_plus_hook)
#endif

// 0 when it's in. The hooks go in once, for the first plugin.
static int plus_add(const struct native_build *b, struct plus_at at_, const char *plugin, pm_fill_fn fill, pm_click_fn click) {
    static int state;               // 1 hooked, -1 couldn't
    if (!state) {
        state = -1;
        pm_fns.props = (void *)NATIVE_AT(b, at_.props);
        pm_fns.with_id = (void *)NATIVE_AT(b, at_.with_id);
        pm_fns.with_icon = (void *)NATIVE_AT(b, at_.with_icon);
        pm_fns.grow = (void *)NATIVE_AT(b, at_.grow);
        // the rows first: without the other hook that one changes nothing
        pm_orig_rows = (pm_rows_fn)native_hook(b, at_.rows, (void *)pm_rows);
        if (pm_orig_rows) pm_orig_plus = (pm_plus_fn)native_hook(b, at_.plus, PM_PLUS_DETOUR);
        if (pm_orig_plus) state = 1;
    }
    if (state < 0 || pm_n == PM_MAX) return -1;
    pm_items[pm_n].plugin = plugin, pm_items[pm_n].fill = fill, pm_items[pm_n].click = click;
    pm_n++;
    return 0;
}

#endif
