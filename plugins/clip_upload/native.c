// SPDX-License-Identifier: GPL-3.0-or-later
// "Send Video as Clip" in the menu of the chat bar's "+". A click asks plugin.py for `pick <channel>`; the rest is
// there, and its question is a dialog.

#include "../../preload/native/dialog.h"
#include "../../preload/native/plus_menu.h"
#include "native.addr.h"

#define CU "ClipUpload"

static int cu_row(struct plus_row *row, const struct me_vec *rows, uint64_t channel, void **cx) {
    static struct me_entry entry = {.plugin = CU, .action = "pick", .label = "Send Video as Clip", .id = "oncord-clip-upload", .icon_name = "Clips", .icon = 0xffff};
    (void)channel;
    (void)cx;
    if (!dl_can_draw()) return 0;
    row->entry = &entry;
    row->place = me_has(rows, "upload-file");
    return 1;
}

static void cu_clicked(uint64_t channel, uint64_t what) {
    char line[40];
    (void)what;
    snprintf(line, sizeof line, "pick %llu", (unsigned long long)channel);
    panel_request(CU, line);
}

static void cu_install(const struct native_build *b) {
    struct plus_at menu = {CU_PLUS, CU_ROWS, CU_PROPS, CU_WITH_ID, CU_WITH_ICON, CU_GROW};
    if (dl_add(b, CU)) fprintf(stderr, "[oncord] " CU ": no window, off\n");
    else if (plus_add(b, menu, CU, cu_row, cu_clicked)) fprintf(stderr, "[oncord] " CU ": couldn't hook the menu of the chat bar's +, off\n");
    else LOG(CU ": an entry in the menu of the chat bar's +\n");
}

NATIVE_PLUGIN(clip_upload, "ClipUpload", CU_BUILDS, CU_NFN, CP_NDATA, cu_install);
#undef NATIVE_PLUGINS
#define NATIVE_PLUGINS (&clip_upload)
