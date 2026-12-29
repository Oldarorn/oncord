// SPDX-License-Identifier: GPL-3.0-or-later
// A cat in a colour of your choice, or a picture of yours, runs after the mouse pointer (follower.h).
// While it's on, Oneko's cat stays away.

#include "native.addr.h"
#include "../../preload/native/follower.h"

// The settings as plugin.py has them. An unknown one is the usual.
static __attribute__((unused)) void buddy_look(struct onk_look *l, const char *figure, const char *size, const char *speed) {
    static const char *const coats[ONK_NCOATS] = {"white", "black", "orange", "grey"};
    static const struct {
        const char *name;
        float stride;
        int step_ms;
    } speeds[] = {{"slow", 5, 100}, {"normal", 7, 80}, {"fast", 11, 60}, {"faster", 16, 40}};
    static const struct {
        const char *name;
        float px;
    } sizes[] = {{"small", 1}, {"normal", 2}, {"large", 3}, {"huge", 4}};
    for (int i = 0; figure && i < ONK_NCOATS; i++)
        if (!strcmp(figure, coats[i])) l->coat = i;
    for (size_t i = 0; size && i < sizeof sizes / sizeof *sizes; i++)
        if (!strcmp(size, sizes[i].name)) l->px = sizes[i].px;
    for (size_t i = 0; speed && i < sizeof speeds / sizeof *speeds; i++)
        if (!strcmp(speed, speeds[i].name)) l->stride = speeds[i].stride, l->step_ms = speeds[i].step_ms;
}

#if NATIVE_LINUX || NATIVE_WINDOWS || NATIVE_MAC
#define BUDDY_NAME "CursorBuddy"
#define BUDDY_PICTURES "https://cdn.discordapp.com/oncord/cursor-buddy/"

static int buddy_now(struct onk_look *l) {
    if (!native_on(BUDDY_NAME)) return 0;
    const char *figure = native_setting(BUDDY_NAME, "figure", "select");
    buddy_look(l, figure, native_setting(BUDDY_NAME, "size", "select"), native_setting(BUDDY_NAME, "speed", "select"));
    if (figure && !strncmp(figure, "own-", 4) && onk_pictures) {
        char address[128];
        snprintf(address, sizeof address, BUDDY_PICTURES "%s.webp", figure + 4);
        l->picture = keep(address);
    }
    return 1;
}
static void buddy_install(const struct native_build *b) { onk_add(b, 0, buddy_now); }
#else   // Intel Macs and no OS: nothing native runs
static void buddy_install(const struct native_build *b) { (void)b; }
#endif

NATIVE_PLUGIN(cursor_buddy, "CursorBuddy", ONK_BUILDS, ONK_NFN, ONK_NDATA, buddy_install);
#undef NATIVE_PLUGINS
#define NATIVE_PLUGINS (&cursor_buddy)
