// SPDX-License-Identifier: GPL-3.0-or-later
// One gradient behind the whole window. Phoenix paints every box through PAINT_QUAD. A box in a
// colour that has a gradient (the "@" lines of native-palette.txt, core/gradients.py) gets the
// piece of it that belongs where the box is.

// Phoenix's drawing library has two colours per box. For more, boxes go on top of each other: the
// first from colour 1 to 2, the next from see-through to colour 3, and so on.

#if defined(HAVE_THEME_START) && defined(HAVE_PAINT_QUAD_START)
#include "../../preload/native/quad.h"
#include "native.software.c"
#define GRADIENTS 16
#define GRADIENT_STOPS 6
#define WINDOW_OPACITY (WINDOW_SIZE + 0x794)   // of what is being painted: the same distance on every system
struct gradient {
    uint32_t rgb;                       // the colour that stands for it, 0xRRGGBB
    float light;
    float x, y;
    int n;
    struct hsla c[GRADIENT_STOPS];
    float at[GRADIENT_STOPS];
    float steps;                        // how many colours a screen can show along it, about
};
static struct gradient gradients[GRADIENTS];   // only the UI thread uses them
static int ngradients;
static void (*orig_paint_quad)(uint8_t *window, struct quad *q);

// oncord.dll has no C library, so no <math.h>
static float gr_abs(float a) { return a < 0 ? -a : a; }
static float gr_min(float a, float b) { return a < b ? a : b; }
static float gr_max(float a, float b) { return a > b ? a : b; }

static float gr_angle(float y, float x) {
    float a = gr_abs(x), b = gr_abs(y), big = gr_max(a, b);
    if (!(big > 0)) return 0;
    float r = gr_min(a, b) / big, more = 0;
    if (r > 0.4142136f) {
        r = (r - 1) / (r + 1);
        more = 45;
    }
    float z = r * r;
    r = r * (1 - z * (1.0f / 3 - z * (1.0f / 5 - z * (1.0f / 7 - z * (1.0f / 9 - z * (1.0f / 11 - z / 13)))))) * 57.29578f + more;
    if (b > a) r = 90 - r;
    if (x < 0) r = 180 - r;
    return y < 0 ? -r : r;
}

static float gr_channel(struct hsla c, float k) {
    k += c.h * 12;
    if (k >= 12) k -= 12;
    float up = gr_min(gr_min(k - 3, 9 - k), 1);
    return c.l - c.s * gr_min(c.l, 1 - c.l) * gr_max(up, -1);
}
static uint32_t gr_rgb(struct hsla c) {
    return (uint32_t)(gr_channel(c, 0) * 255 + 0.5f) << 16 | (uint32_t)(gr_channel(c, 8) * 255 + 0.5f) << 8 |
        (uint32_t)(gr_channel(c, 4) * 255 + 0.5f);
}
static struct hsla gr_hsla(uint32_t rgb) {
    float c[4];
    cr_hsla(rgb << 8 | 0xff, c);
    return (struct hsla){c[0], c[1], c[2], c[3]};
}

static void gr_steps(struct gradient *g) {
    g->steps = 1;
    for (int k = 0; k < g->n - 1; k++)
        for (int c = 0; c < 3; c++) {
            float step = gr_abs(gr_channel(g->c[k], (float)(c * 8 % 12)) - gr_channel(g->c[k + 1], (float)(c * 8 % 12))) * 255;
            g->steps = gr_max(g->steps, step / gr_max(g->at[k + 1] - g->at[k], 0.0001f));
        }
}

// s: the rest of a line, "x y rrggbb@place rrggbb@place ...". x and y: which way, in 1/10000. The
// places are in 1/1000 of the way.
static int gr_parse(const char *s, uint32_t rgba, struct gradient *out) {
    const char *y = strchr(s, ' ');
    if (!y) return 0;
    struct gradient g = {.rgb = rgba >> 8, .light = gr_hsla(rgba >> 8).l, .x = atoi(s) / 10000.0f, .y = atoi(y + 1) / 10000.0f};
    float long_ = g.x * g.x + g.y * g.y;
    if (!(long_ > 0.99f && long_ < 1.01f)) return 0;
    for (s = strchr(y + 1, ' '); s && g.n < GRADIENT_STOPS; s = strchr(s + 1, ' ')) {
        char *end;
        unsigned long long rgb = strtoull(s + 1, &end, 16);
        if (end != s + 7 || *end != '@') return 0;
        float at_ = atoi(end + 1) / 1000.0f;
        if (at_ < -10 || at_ > 10 || (g.n && at_ < g.at[g.n - 1])) return 0;
        g.c[g.n] = gr_hsla((uint32_t)rgb);
        g.at[g.n++] = at_;
    }
    if (g.n < 2) return 0;
    gr_steps(&g);
    *out = g;
    return 1;
}
static void gr_read(const char *s, uint32_t rgba) {
    if (ngradients < GRADIENTS && gr_parse(s, rgba, &gradients[ngradients])) ngradients++;
}

static const struct gradient *gr_of(struct hsla c) {
    uint32_t rgb = 0;
    int have = 0;
    for (int i = 0; i < ngradients; i++) {
        if (gr_abs(gradients[i].light - c.l) > 0.003f) continue;
        if (!have++) rgb = gr_rgb(c);
        if (rgb == gradients[i].rgb) return &gradients[i];
    }
    return NULL;
}

// in: the place it goes across, x, y, width and height. The window, or one part of it
static float gr_along(const struct gradient *g, const float in[4], float x, float y) {
    float len = gr_abs(in[2] * g->x) + gr_abs(in[3] * g->y);
    return ((x - in[0] - in[2] / 2) * g->x + (y - in[1] - in[3] / 2) * g->y) / len + 0.5f;
}

static struct hsla gr_there(const struct gradient *g, float t, float alpha) {
    int k = 0;
    while (k < g->n - 2 && t > g->at[k + 1]) k++;
    float far = g->at[k + 1] - g->at[k], p = far > 0 ? (t - g->at[k]) / far : 1;
    p = gr_max(0, gr_min(1, p));
    uint32_t rgb = 0;
    for (int c = 0; c < 3; c++) {
        float a = gr_channel(g->c[k], (float)(c * 8 % 12)), b = gr_channel(g->c[k + 1], (float)(c * 8 % 12));
        rgb = rgb << 8 | (uint32_t)((a + (b - a) * p) * 255 + 0.5f);
    }
    struct hsla out = gr_hsla(rgb);
    out.a = alpha;
    return out;
}

// Phoenix writes into the box it's given
static void gr_put(uint8_t *window, struct quad q) { orig_paint_quad(window, &q); }

static void gr_paint(uint8_t *window, const struct quad *q, const struct gradient *g, const float in[4]) {
    // the shader measures a box corner to corner: its angle depends on the box's shape, ours mustn't
    float angle = (q->w > q->h ? gr_angle(g->y * q->w / q->h, g->x) : gr_angle(g->y, g->x * q->h / q->w)) + 90;
    float len = gr_abs(in[2] * g->x) + gr_abs(in[3] * g->y), side = gr_abs(g->x) > gr_abs(g->y) ? q->w : q->h;
    float mid = gr_along(g, in, q->x + q->w / 2, q->y + q->h / 2);
    float half = (gr_abs(q->w * g->x) + gr_abs(q->h * g->y)) / 2 / len;
    int first = 0, last = g->n - 2;
    while (first < last && g->at[first + 1] <= mid - half) first++;
    while (last > first && g->at[last] >= mid + half) last--;
    for (int k = first; k <= last; k++) {
        struct quad p = *q;
        p.kind = 1;
        p.space = 0;
        p.angle = angle < 0 ? angle + 360 : angle;
        p.c0 = g->c[k == first ? k : k + 1];
        p.c1 = g->c[k + 1];
        p.c0.a = k == first ? q->solid.a : 0;
        p.c1.a = q->solid.a;
        p.at0 = (g->at[k] - mid) * len / side + 0.5f;
        p.at1 = (g->at[k + 1] - mid) * len / side + 0.5f;
        if (p.at1 - p.at0 < 0.0001f) p.at1 = p.at0 + 0.0001f;
        p.pad = 0;
        if (k < last) memset(p.widths, 0, sizeof p.widths);   // its border goes on top
        orig_paint_quad(window, &p);
    }
}

// A number Phoenix never has for a box (none at all, or endless) must not get into our sums
#define BOX_FAR 10000000
static int box_is_sane(float x, float y, float w, float h) {
    return gr_abs(x) < BOX_FAR && gr_abs(y) < BOX_FAR && gr_abs(w) < BOX_FAR && gr_abs(h) < BOX_FAR;
}

// Without a graphics card a gradient costs about five times as much as one colour, for which
// Phoenix has a short cut. So there a big box is many small ones in one colour each. Only the
// corners and the lines around it are drawn as above. 1: done.
#define PIECES_FROM 20000   // px of a box: a smaller one isn't worth it
#define PIECES_STEPS 128    // more colours than this: pieces that are two or more steps apart
#define PIECES_MOST 2000    // for one gradient over the whole window: Aurora needs 1800
#define PIECES_SMALL 250    // the least a small part gets
// A steep gradient gets wider steps, so that no colours make Discord slow. It goes by where the gradient is, not by
// the box, as all boxes in it have to fit together.
static float pieces_steps(const struct gradient *g, const float in[4], const float size[2]) {
    float wide = in[0] > 0 || in[1] > 0 ? in[2] : gr_max(in[2], size[0]);   // the server list's box is the whole window
    float most = PIECES_SMALL + (PIECES_MOST - PIECES_SMALL) * gr_min(1, wide * in[3] / gr_max(size[0] * size[1], 1));
    float len = gr_abs(in[2] * g->x) + gr_abs(in[3] * g->y), range = g->at[g->n - 1] - g->at[0], steps = gr_min(g->steps, PIECES_STEPS);
    for (; steps > 2; steps *= 0.95f) {
        float rows = in[3] / gr_max(8, gr_min(len / gr_max(gr_abs(g->y) * steps, 0.0001f), size[1])) + 1;
        if (rows * (gr_min(wide * gr_abs(g->x) * steps / len, range * steps + 1) + 1) <= most) break;
    }
    return steps;
}
static int gr_paint_pieces(uint8_t *window, const struct quad *q, const struct gradient *g, const float in[4], int border) {
    float seen, size[2];
    memcpy(&seen, window + WINDOW_OPACITY, sizeof seen);
    memcpy(size, window + WINDOW_SIZE, sizeof size);
    for (int i = 0; i < 4; i++)
        if (!(q->round[i] < BOX_FAR) || !(q->widths[i] < BOX_FAR)) return 0;
    // they overlap, which would show while something fades in. A hard edge between two colours
    // needs the real thing
    if (!(q->w * q->h >= PIECES_FROM) || !(q->solid.a > 0.999f) || !(seen > 0.999f) || g->steps > PIECES_STEPS * 4) return 0;
    float edge = 0;   // the corners' height, twice: the shader looks for a corner in a box's own half
    for (int i = 0; i < 4; i++) edge = gr_max(edge, gr_max(q->round[i], border ? q->widths[i] : 0));
    edge = (float)(int)(edge * 2 + 0.99f);
    if (!(q->h > edge * 2 + 8) || !(q->w > edge * 2)) return 0;

    float x0 = gr_max(q->x, 0), x1 = gr_min(q->x + q->w, size[0]);
    float y0 = gr_max(edge > 0 ? q->y + edge - 1 : q->y, 0), y1 = gr_min(edge > 0 ? q->y + q->h - edge + 1 : q->y + q->h, size[1]);
    float steps = pieces_steps(g, in, size), len = gr_abs(in[2] * g->x) + gr_abs(in[3] * g->y);
    float along = g->x * steps / len, down = gr_abs(g->y) * steps / len;
    float high = (float)(int)gr_max(8, gr_min(1 / gr_max(down, 0.0001f), size[1]));
    // before its first and after its last colour nothing changes: one piece to the end
    int lo = (int)(g->at[0] * steps + 5000) - 5001, hi = (int)(g->at[g->n - 1] * steps + 5001) - 5000;
    struct quad p = *q;
    p.border.a = 0;
    memset(p.widths, 0, sizeof p.widths);
    memset(p.round, 0, sizeof p.round);
    for (float y = y0 > 0 ? (float)(int)(y0 / high) * high : 0; y < y1; y += high) {   // rows at the same places in every box
        float at0 = gr_along(g, in, 0, y + high / 2) * steps;
        float x = x0;
        int k = (int)(at0 + x0 * along + 1000) - 1000;
        if (along > 0 ? k < lo : k > hi) k = along > 0 ? lo : hi;
        p.y = gr_max(y, y0);
        p.h = gr_min(y + high + 1, y1) - p.y;
        while (x < x1) {
            float next = gr_abs(along) < 0.0001f || (along > 0 ? k >= hi : k <= lo) ? x1 : ((float)(along > 0 ? k + 1 : k) - at0) / along;
            next = next < x1 ? (float)(int)(next + 0.5f) : x1;
            if (next > x) {
                p.solid = gr_there(g, ((float)k + 0.5f) / steps, 1);
                p.x = x;
                p.w = gr_min(next + 1, x1) - x;   // the next ones go over the edges, so there is no gap at any scale
                gr_put(window, p);
                x = next;
            }
            k += along > 0 ? 1 : -1;
        }
    }
    if (!(edge > 0)) return 1;
    for (int side = 1; border && side < 4; side += 2) {
        if (!(q->widths[side] > 0)) continue;
        p.solid = q->border;
        p.x = side == 1 ? q->x + q->w - q->widths[1] : q->x;
        p.w = q->widths[side];
        p.y = q->y + edge;
        p.h = q->h - edge * 2;
        gr_put(window, p);
    }
    p = *q;
    p.h = edge;
    p.round[2] = p.round[3] = p.widths[2] = 0;
    gr_paint(window, &p, g, in);
    p = *q;
    p.y = q->y + q->h - edge;
    p.h = edge;
    p.round[0] = p.round[1] = p.widths[0] = 0;
    gr_paint(window, &p, g, in);
    return 1;
}

// Between two colours the shader doesn't go straight: it mixes their sRGB curves and turns that back
static float gr_curve(float v) { return v * (v * (v * 0.305306f + 0.682171f) + 0.012523f); }
static float gr_uncurve(float v) {
    float lo = 0, hi = 1;
    for (int i = 0; i < 14; i++) {
        float mid = (lo + hi) / 2;
        if (gr_curve(mid) < v) lo = mid;
        else hi = mid;
    }
    return (lo + hi) / 2;
}

// What gr_paint shows there. first: the first of the colours it starts from; only that step is curved
static struct hsla gr_shown(const struct gradient *g, float t, int first) {
    if (software() || t <= g->at[first] || t >= g->at[first + 1]) return gr_there(g, t, 1);
    float p = (t - g->at[first]) / (g->at[first + 1] - g->at[first]);
    uint32_t rgb = 0;
    for (int c = 0; c < 3; c++) {
        float a = gr_uncurve(gr_channel(g->c[first], (float)(c * 8 % 12))), b = gr_uncurve(gr_channel(g->c[first + 1], (float)(c * 8 % 12)));
        rgb = rgb << 8 | (uint32_t)(gr_min(gr_curve(a + (b - a) * p), 1) * 255 + 0.5f);
    }
    return gr_hsla(rgb);
}

// A box that fades in from the top or the bottom, as above the chat bar, is one colour from side to
// side. The gradient isn't: so it's cut into columns, each in the colour of its place. 1: done.
#define FADE_MOST 64
#define FADE_FAR 100000   // px: no window ends there
#define FADE_GRID 4   // px: whole pixels at 125, 150 and 175 % too, or a line shows between two
static int gr_paint_fade(uint8_t *window, const struct quad *q, const struct gradient *g, const float in[4]) {
    float up = q->angle < 0 ? -q->angle : q->angle, y = q->y + q->h / 2;
    if (gr_abs(up - 180) > 0.5f && up > 0.5f && gr_abs(up - 360) > 0.5f) return 0;
    for (int i = 0; i < 4; i++)
        if (q->round[i] > 0 || (q->border.a > 0 && q->widths[i] > 0)) return 0;
    float from = gr_along(g, in, q->x, y), to = gr_along(g, in, q->x + q->w, y), lo = g->at[0], hi = g->at[g->n - 1];
    float parts_ = gr_abs(gr_max(lo, gr_min(hi, to)) - gr_max(lo, gr_min(hi, from))) * g->steps / 2;
    int n = (int)gr_min(parts_, FADE_MOST);
    if (n < 2 || !(q->x >= 0) || !(q->x + q->w <= FADE_FAR)) return 0;
    int first = 0;
    while (first < g->n - 2 && g->at[first + 1] <= gr_min(from, to)) first++;
    float step = (float)((int)(q->w / (float)n / FADE_GRID) + 1) * FADE_GRID, end = q->x + q->w;
    float x = q->x;
    for (int k = 0; k <= FADE_MOST && x < end; k++) {
        float next = k == FADE_MOST ? end : gr_min((float)((int)(x / step) + 1) * step, end);
        struct quad p = *q;
        p.x = x;
        p.w = next - x;
        struct hsla c = gr_shown(g, gr_along(g, in, x + p.w / 2, y), first);
        c.a = q->c0.a, p.c0 = c;
        c.a = q->c1.a, p.c1 = c;
        gr_put(window, p);
        x = next;
    }
    return 1;
}

#include "native.parts.c"
#include "native.picture.c"
#include "native.nitro.c"

// g, in: the gradient of the part this box is the background of, if it has its own
static void paint_box(uint8_t *window, struct quad *q, const struct gradient *g, const float in[4]) {
    if ((!g && !ngradients) || q->kind > 1 || !(q->w > 0) || !(q->h > 0) || !box_is_sane(q->x, q->y, q->w, q->h) ||
        (g && !box_is_sane(in[0], in[1], in[2], in[3]))) {
        orig_paint_quad(window, q);
        return;
    }
    float all[4] = {0};
    memcpy(all + 2, window + WINDOW_SIZE, 8);
    int border = q->border.a > 0 && (q->widths[0] > 0 || q->widths[1] > 0 || q->widths[2] > 0 || q->widths[3] > 0);
    const struct gradient *edge = border ? gr_of(q->border) : NULL, *own = g, *from = NULL, *to = NULL;
    if (q->kind) {
        from = own ? own : gr_of(q->c0);
        to = own ? own : gr_of(q->c1);
        g = NULL;
    } else if (!(q->solid.a > 0)) g = NULL;
    else if (!own) g = gr_of(q->solid);
    if (!own) in = all;
    if (!(all[2] >= 1 && all[3] >= 1 && all[2] < 100000 && all[3] < 100000) || !(in[2] >= 1) || !(in[3] >= 1) || (!edge && !g && !from && !to)) {
        orig_paint_quad(window, q);
        return;
    }
    struct quad p = *q;
    float x = q->x + q->w / 2, y = q->y + q->h / 2;
    if (edge) p.border = gr_there(edge, gr_along(edge, all, x, y), q->border.a);
    if (from) p.c0 = gr_there(from, gr_along(from, in, x, y), q->c0.a);
    if (to) p.c1 = gr_there(to, gr_along(to, in, x, y), q->c1.a);
    const struct gradient *fade = to ? to : from;
    if (fade && (from == fade || !(q->c0.a > 0)) && (to == fade || !(q->c1.a > 0)) && gr_paint_fade(window, &p, fade, in)) return;
    if (g && software() && gr_paint_pieces(window, &p, g, in, border)) return;
    if (g) gr_paint(window, &p, g, in);
    else orig_paint_quad(window, &p);
}

static void paint_quad_hook(uint8_t *window, struct quad *q) {
    struct quad own;
    int part = -1;   // whose background this box is
    if (parts_watch) parts_look_above(window, q);
    int nitro_does = nitro_on ? nitro_paint(window, q, &own, &part) : 0;
    if (nitro_does < 0) return;
    if (nitro_does) q = &own;
    else if ((nparts || npictures || parts_watch) && q->kind <= 1 && parts_paint(window, q, &own, &part)) q = &own;
    picture_give_back(window);
    if (part < 0) {
        paint_box(window, q, NULL, NULL);
        return;
    }
    float in[4];
    parts_area(window, part, in);
    int picture = backdrop_shows(part);
    if (picture && q->kind) return;   // the lists' fade above your account would hide the picture
    struct quad box = *q;
    paint_box(window, q, parts[part].gradient ? &parts[part].blend : NULL, in);
    if (picture && box.solid.a > 0.99f) backdrop_paint(window, &box, part, in);
}

static void install_gradients(void) {
    if (!fits(B, PAINT_QUAD) || !(orig_paint_quad = hook_at(PAINT_QUAD, PAINT_QUAD_START, (void *)paint_quad_hook)))
        fprintf(stderr, "[oncord] QuickCSS: no gradients in Phoenix %s, one colour instead\n", B->version);
    if (!orig_paint_quad || !fits(B, CURRENT_VIEW) || region_use())
        fprintf(stderr, "[oncord] QuickCSS: no colours for single parts in Phoenix %s\n", B->version);
    else nitro_on = 1;
}
#else
static int ngradients;
static int software_news(int gradients) {
    (void)gradients;
    return 0;
}
static void parts_clear(void) {}
static void parts_read(const char *name, size_t n, const char *value) {
    (void)name;
    (void)n;
    (void)value;
}
static void gr_read(const char *s, uint32_t rgba) {
    (void)s;
    (void)rgba;
}
static void pictures_clear(void) {}
static void pictures_done(void) {}
static void pictures_read(const char *name, size_t n, const char *s) {
    (void)name;
    (void)n;
    (void)s;
}
static void install_gradients(void) {}
static void install_pictures(void) {}
#endif
