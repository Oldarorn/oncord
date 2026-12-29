# SPDX-License-Identifier: GPL-3.0-or-later
"""ActiveAccountBadge: which account is on the screen, and what native.c leaves of the badges, with a stand-in
Phoenix."""

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
import test_two_accounts as two  # noqa: E402
from native_c import run  # noqa: E402
from test_one_discord_two_accounts import Account, one_discord  # noqa: E402
from test_two_accounts import A, B  # noqa: E402

from parity_common import P, turn_on  # noqa: E402

N = "ActiveAccountBadge"
STAND_INS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LOG(...) ((void)0)
#define native_build known_build
struct known_build { int unused; };
enum { AB_COLLECT, AB_APPLY, AB_FINISH };
struct cr_table { int unused; };
static struct cr_table table;
static const char *front_ = "";
static int on = 1;
static void *fns[3];
#define NATIVE_AT(b, i) ((void)(b), fns[i])
static void cr_reload(struct cr_table *t) { (void)t; }
static const char *cr_opt(struct cr_table *t, const char *key) { (void)t; (void)key; return front_; }
static struct cr_table *cr_table(const char *file) { (void)file; return &table; }
static int native_on(const char *name) { (void)name; return on; }
static void rd_start(void) {}
static int rd_on_tick(void (*fn)(void)) { (void)fn; return 0; }
static int mem_read(void *out, const void *from, size_t n) { memcpy(out, from, n); return 1; }
static void *native_hook(const struct native_build *b, int i, void *detour);
"""
PHOENIX = r"""
// Phoenix: three accounts, each with a Client that has its user's id after a pointer
static struct ab_account acc[3];
static uint64_t clients[3][AB_SPAN / 8], made[3], heap[3];
static int n = 3, state, count, applied, finished;
static uint8_t app[AB_UPDATES_AT + 8];
#define UPDATES (*(uint64_t *)(app + AB_UPDATES_AT))
enum { NONE, DOT, COUNT };
static void account(int i, uint64_t user, uint64_t kind, uint64_t number) {
    acc[i].client = (uint64_t)(uintptr_t)clients[i];
    clients[i][0x67] = 0x20000, clients[i][0x68] = user;
    made[i] = number << 32 | kind;
}
static struct ab_badges *collect(struct ab_badges *out, const struct ab_iter *iter) {
    *out = (struct ab_badges){(uint64_t)n, heap, (uint64_t)n};
    memcpy(heap, made, sizeof heap);
    ((struct ab_iter *)iter)->first = iter->end;   // used up
    return out;
}
static void *native_hook(const struct native_build *b, int i, void *detour) {
    (void)b, (void)i, (void)detour;
    return (void *)collect;
}
static void badge(void) {
    struct ab_iter iter = {acc, acc + n, app};
    struct ab_badges all;
    ab_collect(&all, &iter);
    assert(all.cap == (uint64_t)n);
    state = NONE, count = 0;
    for (uint64_t i = 0; i < all.len; i++) {
        if ((uint32_t)all.at[i] == COUNT) count += (int)(all.at[i] >> 32);
        else if ((uint32_t)all.at[i] == DOT) state = DOT;
    }
    if (count) state = COUNT;
}
static void show(const char *front) { front_ = front; badge(); }
static void apply(uint8_t *a) { assert(a == app && UPDATES == 1); applied++; badge(); }
static void finish(uint8_t *a) { (void)a; finished++; UPDATES--; }

int main(void) {
    assert(sizeof(struct ab_account) == 0x38);
    static const struct native_build b;
    fns[AB_APPLY] = (void *)apply, fns[AB_FINISH] = (void *)finish;
    ab_install(&b);
    account(0, 11, NONE, 0), account(1, 22, COUNT, 12), account(2, 33, DOT, 0);

    show("");   assert(count == 12);                  // not known yet: Discord's own
    show("11"); assert(state == NONE);
    show("22"); assert(count == 12);
    show("33"); assert(state == DOT);
    show("99"); assert(count == 12);                  // none of them
    account(2, 22, DOT, 0);
    show("22"); assert(count == 12);                  // two that fit
    account(2, 33, COUNT, 4);
    show("22"); assert(count == 12);
    show("99"); assert(count == 16);
    n = 1, show("22"); assert(state == NONE);         // one account is left alone
    n = 0, show("22"); assert(state == NONE);
    n = 3;

    show("11"), applied = finished = 0;
    ab_tick(); assert(!applied);                      // nothing new
    front_ = "22";
    ab_tick(); assert(applied == 1 && finished == 1 && !UPDATES && count == 12);
    ab_tick(); assert(applied == 1);
    UPDATES = 1, front_ = "11";
    ab_tick(); assert(applied == 1);                  // Phoenix is in the middle of an update
    UPDATES = 0;
    ab_tick(); assert(applied == 2 && state == NONE);
    on = 0;
    ab_tick(); assert(applied == 3 && count == 16);   // switched off: all of them again
    puts("ok");
    return 0;
}
"""


def front():
    path = P[N].FILE.path
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_follows_the_screen():
    two.fresh()
    a, b = one_discord()
    turn_on(N)
    a.comes_on_screen()
    a.sends(3, {"status": "online", "activities": [], "since": 0, "afk": False})
    assert front() == f"@front\t{A}\n"
    b.sends(3, {"status": "online", "activities": [], "since": 0, "afk": False})
    assert front() == f"@front\t{A}\n", "B isn't on the screen"
    b.comes_on_screen()
    assert front() == f"@front\t{B}\n"
    a.comes_on_screen()
    assert front() == f"@front\t{A}\n"


def test_starts_hidden():
    two.fresh()
    P[N].FILE.options.clear()  # oncord started again, only the file is left
    P[N].FILE.path.write_text(f"@front\t{A}\n", encoding="utf-8")
    turn_on(N)
    b = Account(B)
    b.signs_in()
    b.sends(3, {"status": "online", "activities": [], "since": 0, "afk": False})
    b.says(False)
    assert front() == f"@front\t{A}\n", "B only connected first"
    a = Account(A)
    a.signs_in()
    a.says(False)
    assert front() == f"@front\t{A}\n"
    b.says(True)
    assert front() == f"@front\t{B}\n"


def test_leaves_one_badge():
    src = (pathlib.Path(__file__).parent / "native.c").read_text(encoding="utf-8")
    src = re.sub(r"^#include .*$", "", src[: src.index("NATIVE_PLUGIN(")], flags=re.M)
    assert run(STAND_INS + src + PHOENIX) in (None, "ok\n")


if __name__ == "__main__":
    test_follows_the_screen()
    test_starts_hidden()
    test_leaves_one_badge()
    print("ok")
