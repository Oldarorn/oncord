// SPDX-License-Identifier: GPL-3.0-or-later
// ActiveAccountBadge: where Phoenix adds up the accounts for the badge on the app's icon.

// Found from "app badge", the trace text of discord-desktop-platform's badge.rs.
//   AB_COLLECT  Vec<Badge> f(&mut out, iter {first, end, app}): one badge per signed-in account, for
//               the sum right after it. AB_APPLY is its only caller
//   AB_APPLY    f(&mut App): works the badge out and gives it to Windows when it changed
//   AB_FINISH   App::finish_update(&mut App): the count of updates is at +0x5f0
//   AB_TASK     the task that calls AB_APPLY between the two, here only for that offset
// An account is 0x38 bytes, its Client at +0x20 (AB_KEY reads that and +0x30 for the per-account state).

enum { AB_COLLECT, AB_APPLY, AB_FINISH, AB_TASK, AB_KEY, AB_NFN };
enum { AB_NDATA };

static const struct native_build AB_BUILDS[] = {
#if NATIVE_WINDOWS
    {"2.0.102170",
     .fn = {
        [AB_COLLECT] = {0x9c49be0, 0xa4, 0xa4a87fdc0c5ef0a6},    // the whole function, as all here
        [AB_APPLY]   = {0x9ed603c, 0x310, 0x3ffca396eb75e307},
        [AB_FINISH]  = {0xb9214a0, 0x34, 0xd4a704646642d77a},
        [AB_TASK]    = {0x9fc0ee0, 0x204, 0x6bbef3aa16cabd1e},
        [AB_KEY]     = {0xa3cbf95, 0x1e, 0x3ff9d72ba9ddbf93},
     },
     // push rbp; push rsi; push rdi; push rbx; sub rsp, 0x48; lea rbp, [rsp+0x40]; mov qword ptr [rbp], -2
     .start = {[AB_COLLECT] = START(0x55, 0x56, 0x57, 0x53, 0x48, 0x83, 0xec, 0x48, 0x48, 0x8d, 0x6c, 0x24, 0x40,
                                    0x48, 0xc7, 0x45, 0x00, 0xfe, 0xff, 0xff, 0xff)}},
#endif
    {0},
};
