// SPDX-License-Identifier: GPL-3.0-or-later
// ImageZoom: Phoenix's picture viewer. The call that paints a picture is PAINT_IMAGE (preload/core/build.h).

#include "../../preload/native/chat_pane.h"
#include "../../preload/native/redraw.h"

// IZ_STAGE  draws what the viewer shows: (sret, viewer, place, window, cx). It's called by the view "media-viewer-pan"
//           and by the viewer's own render, which names itself "media-viewer". It reads the zoom now (+0x53c) and
//           where the picture is (+0x520); the one that draws the picture ("media-viewer-image-menu") reads the zoom
//           you asked for (+0x55c), and takes the original instead of a smaller copy when that's over 1.001.
// The rest: chat_pane.h's rows for the window's events
enum {
    IZ_STAGE = CP_DROP + 1,
    IZ_NFN
};
enum { IZ_NDATA };

static const struct native_build IZ_BUILDS[] = {
#if NATIVE_LINUX
    {"2.0.102170",
     .fn = {
        [CP_DISPATCH] = {0x166d6220, 0x40, 0x66af24e7f5dda34f},
        [CP_DROP]     = {0x16529810, 0x40, 0x82e607918c4c8454},
        [IZ_STAGE] = {0xf896835, 0x40, 0xa8b63775cc17a250},
     },
     .start = {
        [CP_DISPATCH] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x81, 0xec, 0xc8, 0x08, 0x00, 0x00),   // push rbp, r15, r14, r13, r12, rbx; sub rsp, 0x8c8
        [IZ_STAGE] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x81, 0xec, 0x48, 0x05, 0x00, 0x00),   // sub rsp, 0x548
     }},
    {"2.0.102204",
     .fn = {
        [CP_DISPATCH] = {0x166df860, 0x40, 0x66af24e7f5dda34f},
        [CP_DROP]     = {0x16532e50, 0x40, 0x026628bcee7cba8c},
        [IZ_STAGE] = {0xf8987f5, 0x40, 0xa8b63775cc17a250},
     },
     .start = {
        [CP_DISPATCH] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x81, 0xec, 0xc8, 0x08, 0x00, 0x00),   // push rbp, r15, r14, r13, r12, rbx; sub rsp, 0x8c8
        [IZ_STAGE] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x53, 0x48, 0x81, 0xec, 0x48, 0x05, 0x00, 0x00),   // sub rsp, 0x548
     }},
#elif NATIVE_WINDOWS
    {"2.0.102170",
     .fn = {
        [CP_DISPATCH] = {0xb95c030, 0x40, 0xb20b03219152aa55},
        [CP_DROP]     = {0xb858cd0, 0x40, 0x3ec17e37440949d7},
        [IZ_STAGE] = {0x54e09e8, 0x40, 0xe1e746ca0230e8f2},
     },
     .start = {
        [CP_DISPATCH] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x53, 0x48, 0x81, 0xec, 0x38, 0x0a, 0x00, 0x00),   // push rbp, r15, r14, r13, r12, rsi, rdi, rbx; sub rsp, 0xa38
        [IZ_STAGE] = START(0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x53, 0x48, 0x81, 0xec, 0xd8, 0x05, 0x00, 0x00),   // sub rsp, 0x5d8
     }},
#elif NATIVE_MAC
    {"2.0.102170",
     .fn = {
        [CP_DISPATCH] = {0x10aa02080, 0x40, 0xc1b8bafd3d06b859},
        [CP_DROP]     = {0x10a961680, 0x40, 0x925f7891ef0e5f5f},
        [IZ_STAGE] = {0x1049cf520, 0x40, 0xa2975349882af2b3},
     },
     .start = {
        [CP_DISPATCH] = START(A64(0x6db923e9), A64(0xa9016ffc), A64(0xa90267fa), A64(0xa9035ff8)),   // stp d9, d8, [sp, #-0x70]!; stp x28, x27 / x26, x25 / x24, x23
        [IZ_STAGE] = START(A64(0x6db63bef), A64(0x6d0133ed), A64(0x6d022beb), A64(0x6d0323e9)),   // stp x4
     }},
#endif
    {0},
};
