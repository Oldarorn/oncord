// SPDX-License-Identifier: GPL-3.0-or-later
// Parts are based on Sunbird's active-account-badge (unread_badge/active.rs, clients.rs and locate/badge.rs,
// github.com/sunbird-tools/sunbird), by the Sunbird contributors, EUPL-1.2, shared here under GPL-3.0. Changed for
// oncord, December 2026.
// The badge on Discord's icon counts only the account on the screen. Nothing is marked as read: Phoenix
// still asks every account, and only the sum after that sees one. plugin.py writes
// native-active-badge.txt:
// @front<TAB>the id of the account on the screen (empty: not known)
// Whenever it isn't clear which account that is, the badge stays Discord's own.

#include "../../preload/native/chat_rows.h"
#include "../../preload/native/redraw.h"
#include "native.addr.h"

#define AB_UPDATES_AT 0x5f0   // App: updates under way (AB_FINISH, AB_TASK)

struct ab_account {
    uint64_t before[4], client, after[2];   // client: an Arc of libdiscord's Client
};
struct ab_iter {
    const struct ab_account *first, *end;
    uint8_t *app;
};
struct ab_badges {
    uint64_t cap, *at, len;   // each: a u32 state (0 none, 1 dot, 2 count) and a u32 count
};
typedef struct ab_badges *(*ab_collect_fn)(struct ab_badges *out, const struct ab_iter *iter);
typedef void (*ab_app_fn)(uint8_t *app);

static ab_collect_fn ab_orig;
static const struct native_build *ab_b;
static struct cr_table *ab_file;
static uint8_t *ab_app;
static uint64_t ab_shown;     // what the last badge was made for

static uint64_t ab_front(void) {
    if (!native_on("ActiveAccountBadge")) return 0;
    cr_reload(ab_file);
    const char *front = cr_opt(ab_file, "front");
    return front && *front ? strtoull(front, NULL, 10) : 0;
}

// The Client keeps its login as an Arc<String> with the user's id right after it, somewhere in its first
// AB_SPAN bytes (Sunbird found that). Only compared, never kept. Returns where, or 0.
#define AB_SPAN 0x800
static int ab_signed_in(uint64_t client, uint64_t user) {
    uint64_t w[AB_SPAN / 8];
    if (client < 0x10000 || client % 8 || !mem_read(w, (const void *)(uintptr_t)client, sizeof w)) return 0;
    for (int i = 1; i < AB_SPAN / 8; i++)
        if (w[i] == user && w[i - 1] > 0x10000 && w[i - 1] < 1ull << 47 && !(w[i - 1] % 8)) return i * 8;
    return 0;
}

// Leaves only `front`'s badge. 0 if it isn't there exactly once: then nothing is changed.
static int ab_select(const struct ab_account *accounts, struct ab_badges *badges, uint64_t front) {
    uint64_t n = badges->len, found = n;
    if (!front || n < 2 || n > badges->cap || !badges->at) return 0;
    for (uint64_t i = 0; i < n; i++)
        if (ab_signed_in(accounts[i].client, front)) {
            if (found != n) return 0;
            found = i;
        }
    if (found == n) return 0;
    badges->at[0] = badges->at[found];
    badges->len = 1;          // nothing in them needs a drop, and cap stays for the free
    return 1;
}

static struct ab_badges *ab_collect(struct ab_badges *out, const struct ab_iter *iter) {
    struct ab_iter was = *iter;   // the original uses it up
    struct ab_badges *r = ab_orig(out, iter);
    static int said = -1;
    uint64_t front = ab_front();
    int one = 0;
    if (was.first && was.end >= was.first && (uint64_t)(was.end - was.first) == out->len) one = ab_select(was.first, out, front);
    if (front && out->len && one != said) {
        said = one;
        LOG("ActiveAccountBadge: %s\n", one ? "only the account on the screen" : "one account, or it isn't clear which is on the screen");
    }
    ab_app = was.app;
    ab_shown = front;
    rd_start();
    return r;
}

// Phoenix makes the badge again when a count changes, not when you switch accounts.
static void ab_tick(void) {
    uint64_t front = ab_front();
    if (!ab_app || front == ab_shown) return;
    uint64_t *updates = (uint64_t *)(ab_app + AB_UPDATES_AT);
    if (*updates) return;     // in the middle of one: at the next tick
    ab_shown = front;
    ++*updates;
    ((ab_app_fn)NATIVE_AT(ab_b, AB_APPLY))(ab_app);
    ((ab_app_fn)NATIVE_AT(ab_b, AB_FINISH))(ab_app);
}

static void ab_install(const struct native_build *b) {
    ab_b = b;
    ab_file = cr_table("native-active-badge.txt");
    if (!ab_file || rd_on_tick(ab_tick)) {
        fprintf(stderr, "[oncord] ActiveAccountBadge: no room, off\n");
        return;
    }
    ab_orig = (ab_collect_fn)native_hook(b, AB_COLLECT, (void *)ab_collect);
    LOG("ActiveAccountBadge: %s\n", ab_orig ? "hooked" : "couldn't hook");
}

NATIVE_PLUGIN(active_account_badge, "ActiveAccountBadge", AB_BUILDS, AB_NFN, AB_NDATA, ab_install);
#undef NATIVE_PLUGINS
#define NATIVE_PLUGINS (&active_account_badge)
