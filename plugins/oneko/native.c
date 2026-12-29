// SPDX-License-Identifier: GPL-3.0-or-later
// A small cat runs after the mouse pointer (follower.h).

#include "native.addr.h"
#include "../../preload/native/follower.h"

#if NATIVE_LINUX || NATIVE_WINDOWS || NATIVE_MAC
static int onk_plain(struct onk_look *l) {
    (void)l;   // the usual one
    return native_on("Oneko");
}
static void onk_install(const struct native_build *b) { onk_add(b, 1, onk_plain); }
#else   // Intel Macs and no OS: nothing native runs
static void onk_install(const struct native_build *b) { (void)b; }
#endif

NATIVE_PLUGIN(oneko, "Oneko", ONK_BUILDS, ONK_NFN, ONK_NDATA, onk_install);
#undef NATIVE_PLUGINS
#define NATIVE_PLUGINS (&oneko)
