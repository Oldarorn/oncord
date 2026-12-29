// SPDX-License-Identifier: GPL-3.0-or-later
// Every picture Phoenix paints. One hook for the plugins that look at them or paint one themselves.

// PAINT_IMAGE  gpui Window::paint_image: (window, &clip, &bounds, &corners, Arc<RenderImage>, frame,
//              grey) -> error or 0. Found by watching what gets the place and size of each picture on
//              the screen. `clip` is the part of `bounds` that shows, and the corners are its corners.
//              The call takes the Arc over: its first word counts who holds it.
#ifndef ONCORD_PAINT_IMAGE_H
#define ONCORD_PAINT_IMAGE_H

typedef void *(*pi_fn)(uint8_t *window, const float *clip, const float *at_, const float *corners, int64_t *image,
    size_t frame, uint32_t grey);
static pi_fn pi_orig;                // Phoenix's own, for painting one
static pi_fn pi_instead;             // ImageZoom: called in its place
static int (*pi_take)(const float *at_, int64_t *image);   // the pictures behind Discord: 1 if the Arc is theirs now

static void *pi_hook(uint8_t *window, const float *clip, const float *at_, const float *corners, int64_t *image, size_t frame, uint32_t grey) {
    if (pi_take && pi_take(at_, image)) return NULL;
    return (pi_instead ? pi_instead : pi_orig)(window, clip, at_, corners, image, frame, grey);
}

// 0 when the hook is in
static int pi_use(void) {
#ifdef HAVE_PAINT_IMAGE_START
    static int tried;
    if (!tried++ && fits(B, PAINT_IMAGE)) pi_orig = (pi_fn)hook_at(PAINT_IMAGE, PAINT_IMAGE_START, (void *)pi_hook);
#endif
    return pi_orig ? 0 : -1;
}

#endif
