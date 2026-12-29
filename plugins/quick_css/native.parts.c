// SPDX-License-Identifier: GPL-3.0-or-later
// A colour of its own for one part of the window (the "&" lines of native-palette.txt). Phoenix has
// one token for the server and the channel list, and one for the chat, the member list and
// threads. So where a box in such a colour is painted decides which one it gets.

// Most are painted by a region's own view. Three aren't, the window paints them itself and their
// place tells which they are: the box the size of the window, which shows behind the server list
// and in the bar at the top; the one behind the chat, from the channel list down to the bottom; and
// the one around your account, in the bottom corner of the channel list. Settings, posts in a forum
// and cards have the same token as that last one.

#include "../../preload/native/regions.h"
#define PARTS_VIEWS_AT NUMBER(0x2e30, 0x41c8)   // window: the views being drawn, a Vec (capacity, pointer, length)
#define PARTS_DEEP 32                           // views in each other
#define PARTS_WIDE 60                           // px: a part is wider, a scroll bar isn't at any zoom
#define PARTS_CORNER 40                         // px from the window's bottom to your account's box, at most

static const char *const PART_NAMES[REGIONS] = {"rail", "sidebar", "header", "main", "members", "panel", "thread"};
enum {
    PART_LISTS,
    PART_CHAT,
    PART_PANEL,
    PART_TOKENS
};
static const char *const PART_TOKEN_NAMES[PART_TOKENS] = {"background-base-lowest", "background-base-lower", "background-base-low"};
static const uint8_t PART_TOKEN[REGIONS] = {PART_LISTS, PART_LISTS, PART_CHAT, PART_CHAT, PART_CHAT, PART_PANEL, PART_CHAT};

static struct {
    int set, gradient;
    struct hsla colour;
    struct gradient picked, blend;   // it goes across the part alone. blend: as it's drawn, see parts_fit
} parts[REGIONS];
static int nparts, parts_gradients;
static float parts_text = 1;   // how light the theme's text is
// The user is choosing a part in this window (native.edit.c): note where they are
static const void *parts_watch;
static float parts_seen[7][4];
static int parts_above;   // something lies over them: a ringing call, a window
static float parts_above_at[4];   // around it, as far as it's known
static int nitro_on;   // the parts can be told apart, for native.nitro.c and native.picture.c
static struct {
    uint32_t rgb;
    float light;   // -1: see-through or not known, nothing is replaced
} parts_from[PART_TOKENS];
static float parts_lists_left = 72, parts_lists_right;   // the channel list's edges, as last painted
static float parts_at[REGIONS][4];                      // where each part is, as last painted

static void parts_clear(void) {
    memset(parts, 0, sizeof parts);
    nparts = parts_gradients = 0;
}

// The ready-made gradients are dark. Under a light theme's dark text a dark colour is drawn as light as it was
// dark, and under light text a light one as dark
static struct hsla parts_fit(struct hsla c) {
    if (parts_text < 0.5f) c.l = gr_max(c.l < 0.5f ? 1 - c.l : c.l, 0.7f);
    else c.l = gr_min(c.l > 0.5f ? 1 - c.l : c.l, 0.35f);
    return c;
}
static uint32_t parts_fitting(uint32_t rgb) { return gr_rgb(parts_fit(gr_hsla(rgb))); }   // for the Themes page
static void parts_blend(int i) {
    parts[i].blend = parts[i].picked;
    for (int k = 0; k < parts[i].blend.n; k++) parts[i].blend.c[k] = parts_fit(parts[i].blend.c[k]);
    gr_steps(&parts[i].blend);
}

static void parts_read(const char *name, size_t n, const char *value) {
    char *end;
    unsigned long long rgba = strtoull(value, &end, 16);
    if (end != value + 8 || (*end && *end != ' ')) return;
    for (int i = 0; i < REGIONS; i++)
        if (strlen(PART_NAMES[i]) == n && !memcmp(PART_NAMES[i], name, n)) {
            nparts += !parts[i].set;
            parts[i].set = 1;
            parts[i].colour = gr_hsla((uint32_t)(rgba >> 8));
            parts[i].gradient = *end && gr_parse(end + 1, (uint32_t)rgba, &parts[i].picked);
            if (parts[i].gradient) parts_blend(i), parts_gradients++;
        }
}

static long palette_token(const char *name, size_t n);

// t: the theme's colours, each time Phoenix asks for them
static void parts_theme(const uint32_t *t) {
    static long places[PART_TOKENS];
    static uint32_t last[PART_TOKENS];
    static long text;
    static int known;
    if (!known) text = palette_token("text-default", 12);
    float light = text < 0 || (t[text] & 0xff) < 0x80 ? 1 : gr_hsla(t[text] >> 8).l;
    if (light != parts_text) {
        parts_text = light;
        for (int i = 0; i < REGIONS; i++)
            if (parts[i].gradient) parts_blend(i);
    }
    for (int i = 0; i < PART_TOKENS; i++) {
        if (!known) places[i] = palette_token(PART_TOKEN_NAMES[i], strlen(PART_TOKEN_NAMES[i]));
        uint32_t now = places[i] < 0 ? 0 : t[places[i]];
        if (known && now == last[i]) continue;
        last[i] = now;
        parts_from[i].rgb = now >> 8;
        parts_from[i].light = (now & 0xff) < 0x80 ? -1 : gr_hsla(now >> 8).l;
    }
    known = 1;
}

// Which of the three tokens, one bit each: a theme can have the same colour twice
static int parts_match(struct hsla c) {
    int found = 0;
    for (int i = 0; i < PART_TOKENS; i++)
        if (gr_abs(parts_from[i].light - c.l) <= 0.003f && gr_rgb(c) == parts_from[i].rgb) found |= 1 << i;
    return found;
}

// The innermost region being painted; -1 for none, -2 if it can't be told
static int parts_region(const uint8_t *window) {
    uint64_t v[3], views[PARTS_DEEP];
    if (!mem_read(v, window + PARTS_VIEWS_AT, sizeof v) || v[2] > v[0] || v[0] > 4096) return -2;
    if (!v[2]) return -1;
    size_t n = v[2] < PARTS_DEEP ? v[2] : PARTS_DEEP;
    if (!mem_read(views, (const void *)(uintptr_t)(v[1] + 8 * (v[2] - n)), n * 8)) return -2;
    while (n--) {
        int kind = region_of(views[n]);
        if (kind >= 0) return kind;
    }
    return -1;
}

// The background of a list, the chat or a thread goes down to the window's bottom. Tall boxes in it are
// narrow (a scroll bar) or end elsewhere (a picture, an embed).
static int parts_column(const uint8_t *window, const struct quad *q) {
    float size[2];
    memcpy(size, window + WINDOW_SIZE, sizeof size);
    return q->w >= PARTS_WIDE && q->h > size[1] / 2 && gr_abs(q->y + q->h - size[1]) <= 2;
}

static int parts_place(const uint8_t *window, const struct quad *q, int tokens) {
    int kind = parts_region(window);
    float size[2];
    memcpy(size, window + WINDOW_SIZE, sizeof size);
    if (kind == REGION_SIDEBAR && tokens & 1 << PART_LISTS && parts_column(window, q)) parts_lists_left = q->x, parts_lists_right = q->x + q->w;
    if (kind != -1) return kind;
    // ...or the fade above your account, left of the channel list
    if (tokens & 1 << PART_LISTS && q->x <= 0 && (q->kind || (q->y <= 0 && q->w >= size[0] && q->h >= size[1]))) return REGION_RAIL;
    if (tokens & 1 << PART_CHAT && gr_abs(q->x - parts_lists_right) <= 2 && parts_column(window, q))
        return REGION_MAIN;
    if (tokens & 1 << PART_PANEL && q->x + q->w <= parts_lists_right + 1 && q->y + q->h <= size[1] && q->y + q->h > size[1] - PARTS_CORNER)
        return REGION_PANEL;
    return -1;
}

// Friends paint "Active Now" as a column of its own, and what is below their top bar once more, a forum too:
// the window's own box for the chat is the whole
static int parts_inside(const uint8_t *window, int kind, const struct quad *q) {
    const float *whole = parts_at[REGION_MAIN];
    if (kind != REGION_MAIN || parts_region(window) != REGION_MAIN) return 0;
    return q->x > parts_lists_right + 2 || (q->y > whole[1] + 1 && gr_abs(q->x - whole[0]) <= 1 && gr_abs(q->w - whole[2]) <= 1);
}

static int parts_here(const uint8_t *window, const struct quad *q, int tokens) {
    int kind = parts_place(window, q, tokens);
    // the biggest boxes tell where a part is, others lie in it: buttons in your account's, for one
    if (kind == REGION_PANEL ? q->w > parts_lists_right * 0.7f : kind >= 0 && parts_column(window, q) && !parts_inside(window, kind, q)) {
        memcpy(parts_at[kind], &q->x, sizeof parts_at[kind]);
        if (window == parts_watch) memcpy(parts_seen[kind], &q->x, sizeof parts_seen[kind]);
    }
    return kind;
}

// Phoenix paints what lies over everything last, straight from the window's own view. Smaller boxes are
// names that show under the mouse.
#define PARTS_ABOVE_W 180
#define PARTS_ABOVE_H 130
static void parts_look_above(const uint8_t *window, const struct quad *q) {
    uint64_t deep;
    if (window != parts_watch || q->kind || !(q->solid.a > 0.5f) || !(q->w >= PARTS_ABOVE_W) || !(q->h >= PARTS_ABOVE_H)) return;
    if (!mem_read(&deep, window + PARTS_VIEWS_AT + 16, sizeof deep) || deep != 1) return;
    parts_above = 1;
    float *in = parts_above_at;
    if (!(in[2] > 0)) {
        memcpy(in, &q->x, sizeof parts_above_at);
        return;
    }
    float right = gr_max(in[0] + in[2], q->x + q->w), low = gr_max(in[1] + in[3], q->y + q->h);
    in[0] = gr_min(in[0], q->x), in[1] = gr_min(in[1], q->y);
    in[2] = right - in[0], in[3] = low - in[1];
}

// The server list is its column alone. The bar at the top has its colour, too
static void parts_area(const uint8_t *window, int kind, float in[4]) {
    if (kind == REGION_RAIL) {
        in[0] = in[1] = 0;
        in[2] = parts_lists_left;
        memcpy(in + 3, window + WINDOW_SIZE + 4, sizeof in[3]);
        return;
    }
    memcpy(in, parts_at[kind == REGION_HEADER ? REGION_MAIN : kind], 4 * sizeof *in);
}

// 1: *out is q in its part's own colour. *part: the one this box is the background of, if it is one
static int parts_paint(const uint8_t *window, const struct quad *q, struct quad *out, int *part) {
    int solid = !q->kind && q->solid.a > 0 ? parts_match(q->solid) : 0;
    int from = q->kind == 1 ? parts_match(q->c0) : 0, to = q->kind == 1 ? parts_match(q->c1) : 0;
    if (!solid && !from && !to) return 0;
    int kind = parts_here(window, q, solid | from | to);
    if (kind < 0) return 0;
    int token = 1 << PART_TOKEN[kind];
    if ((solid | from | to) & token) *part = kind;
    if (!parts[kind].set) return 0;
    struct hsla own = parts[kind].colour;
    *out = *q;
    if (solid & token) own.a = q->solid.a, out->solid = own;
    if (from & token) own.a = q->c0.a, out->c0 = own;
    if (to & token) own.a = q->c1.a, out->c1 = own;
    return 1;
}
