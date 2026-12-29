// SPDX-License-Identifier: GPL-3.0-or-later
// The user's own pictures behind Discord, or behind one part of it (the "%" lines of native-palette.txt, core/backgrounds.py).
// It's painted right after a part's background, on top of its colour and as strong as the user set.

// Phoenix loads and keeps the picture itself: a tiny square at the start of the overlay list
// (overlay.h) asks for its address, which oncord answers (plugin.py on_cdn), and pi_hook takes the
// loaded picture from the square. A picture that isn't there never comes, and nothing changes.

#include "../../preload/native/follower.h"
#include "../../preload/native/paint_image.h"

#define PICTURE_ADDRESS "https://cdn.discordapp.com/oncord/background/%s.webp"
#define PICTURE_AT -7000.0f       // the squares' left edge, far outside the window; the next is 100 px more left
#define PICTURE_WAIT_MS 20000     // the square goes after this. The next change to the colours tries again

struct picture {
    const char *address;          // kept for good, so the same address is the same pointer. NULL: a free place
    int64_t *image;               // Phoenix's Arc, one count of it is ours. NULL: not loaded yet
    long long since;
};
#define PICTURE_SIDE 64
#define PICTURES 18               // twice as many as are in use: a new one has a place before the old one is gone
static struct picture pictures[PICTURES];
static int npictures;             // loaded ones that are in use
static int pictures_can;
struct backdrop {
    int set, picture;             // picture -1: the window's, as strong as this says
    float w, h, strength;
};
static struct backdrop backdrops[REGIONS + 1];   // the last one is the window's
static int64_t *picture_gone[PICTURES];   // not used any more, Phoenix gets our count back

static void palette_show(void);

static int picture_place(const char *address) {
    int free_ = -1;
    for (int i = 0; i < PICTURES; i++) {
        if (pictures[i].address == address) return i;
        if (!pictures[i].address && free_ < 0) free_ = i;
    }
    if (free_ >= 0) pictures[free_] = (struct picture){address, NULL, 0};
    return free_;
}

static void pictures_clear(void) { memset(backdrops, 0, sizeof backdrops); }

// A line: "window" or a part's name, then "<16 hex digits> width height strength", strength in percent. A
// part without a picture of its own has "- 0 0 strength"
static void pictures_read(const char *name, size_t n, const char *s) {
    int at_ = n == 6 && !memcmp(name, "window", 6) ? REGIONS : -1, digits = 0;
    for (int i = 0; i < REGIONS; i++)
        if (strlen(PART_NAMES[i]) == n && !memcmp(PART_NAMES[i], name, n)) at_ = i;
    char file[17] = {0};
    while (digits < 16 && ((s[digits] >= '0' && s[digits] <= '9') || (s[digits] >= 'a' && s[digits] <= 'f'))) file[digits] = s[digits], digits++;
    int own = digits == 16;
    s += own ? 16 : 1;
    if (at_ < 0 || (!own && (at_ == REGIONS || s[-1] != '-')) || *s != ' ') return;
    const char *h = strchr(s + 1, ' '), *strength = h ? strchr(h + 1, ' ') : NULL;
    if (!strength) return;
    struct backdrop b = {1, -1, (float)atoi(s + 1), (float)atoi(h + 1), (float)atoi(strength + 1) / 100};
    if ((own && (!(b.w >= 1) || !(b.h >= 1))) || !(b.strength >= 0) || !(b.strength <= 1) || (at_ == REGIONS && !(b.strength > 0))) return;
    if (own) {
        char address[96];
        snprintf(address, sizeof address, PICTURE_ADDRESS, file);
        b.picture = picture_place(keep(address));
        if (b.picture < 0) return;
    }
    backdrops[at_] = b;
}

static int picture_used(int i) {
    for (int k = 0; k <= REGIONS; k++)
        if (backdrops[k].set && backdrops[k].picture == i) return 1;
    return 0;
}

// After all lines. Before them the old ones' places aren't free, so a change of only the strength
// loads nothing.
static void pictures_done(void) {
    npictures = 0;
    for (int i = 0; i < PICTURES; i++) {
        struct picture *p = &pictures[i];
        if (picture_used(i)) {
            if (p->image) npictures++;
            else p->since = 0;
            continue;
        }
        for (size_t k = 0; p->image && k < COUNT(picture_gone); k++)
            if (!picture_gone[k]) {
                picture_gone[k] = p->image;
                p->image = NULL;
            }
        *p = (struct picture){0};
    }
}

static void *picture_draw(uint8_t *window, const float *clip, const float *at_, const float *round, int64_t *image) {
    __atomic_add_fetch(image, 1, __ATOMIC_RELAXED);   // the call takes one
    return pi_orig(window, clip, at_, round, image, 0, 0);
}

static void picture_give_back(uint8_t *window) {
    static const float nowhere[4];
    for (size_t k = 0; k < COUNT(picture_gone); k++)
        if (picture_gone[k]) {
            pi_orig(window, nowhere, nowhere, nowhere, picture_gone[k], 0, 0);
            picture_gone[k] = NULL;
        }
}

// The piece of b's picture that is behind the box q. The picture covers `in`.
static void picture_piece(uint8_t *window, const struct quad *q, const struct backdrop *b, float strength, const float in[4]) {
    if (!(q->w > 0) || !(q->h > 0) || !(in[2] > 0) || !(in[3] > 0) || !(strength > 0)) return;
    float scale = gr_max(in[2] / b->w, in[3] / b->h), seen, faint;
    float at_[4] = {in[0] + (in[2] - b->w * scale) / 2, in[1] + (in[3] - b->h * scale) / 2, b->w * scale, b->h * scale};
    memcpy(&seen, window + WINDOW_OPACITY, sizeof seen);
    faint = seen * strength;
    memcpy(window + WINDOW_OPACITY, &faint, sizeof faint);
    picture_draw(window, &q->x, at_, q->round, pictures[b->picture].image);
    memcpy(window + WINDOW_OPACITY, &seen, sizeof seen);
}

static int backdrop_ready(const struct backdrop *b) { return b->set && b->picture >= 0 && pictures[b->picture].image; }

static int backdrop_shows(int part) {
    if (part < 0 || !npictures) return 0;
    const struct backdrop *own = &backdrops[part], *all = &backdrops[REGIONS];
    if (backdrop_ready(own)) return own->strength > 0;
    return backdrop_ready(all) && (!own->set || own->strength > 0);
}

// q: a box of this part's background, in: where the part is
static void backdrop_paint(uint8_t *window, const struct quad *q, int part, const float in[4]) {
    const struct backdrop *own = &backdrops[part], *all = &backdrops[REGIONS];
    float size[4] = {0};
    memcpy(size + 2, window + WINDOW_SIZE, 8);
    if (!backdrop_ready(own)) {
        picture_piece(window, q, all, own->set && own->picture < 0 ? own->strength : all->strength, size);
        return;
    }
    struct quad rest = *q;
    if (part == REGION_RAIL && q->x + q->w > in[0] + in[2]) {   // its box is the whole window, its picture isn't in the bar at the top
        struct quad column = *q;
        column.w = gr_max(0, in[0] + in[2] - q->x);
        rest.x = in[0] + in[2];
        rest.w = q->x + q->w - rest.x;
        if (backdrop_ready(all)) picture_piece(window, &rest, all, all->strength, size);
        picture_piece(window, &column, own, own->strength, in);
        return;
    }
    picture_piece(window, q, own, own->strength, in);
}

// at_: a picture's place, larger than its square on one side if it isn't square itself. Phoenix's own
// pictures can be anywhere, also far outside the window.
static int picture_take(const float *at_, int64_t *image) {
    float side = ZOOMED(PICTURE_SIDE), left = at_[0] + (at_[2] - side) / 2, place = (PICTURE_AT - left) / 100;
    if (!(place > -0.5f && place < PICTURES - 0.5f)) return 0;
    int i = (int)(place + 0.5f);
    if (!(gr_abs(place - (float)i) * 100 < 2) || !(gr_abs(at_[1] + (at_[3] - side) / 2) < 2)) return 0;
    if (!(gr_abs(gr_min(at_[2], at_[3]) - side) < 2)) return 0;
    if (!pictures[i].address || pictures[i].image || !picture_used(i)) return 0;
    pictures[i].image = image;
    npictures++;
    LOG("QuickCSS: your picture is here\n");
    rd_after(1, palette_show);   // not now, Phoenix is in the middle of a frame
    return 1;
}

#if NATIVE_LINUX || NATIVE_WINDOWS || NATIVE_MAC
static void picture_list_cb(struct ov_vec *v, void *window, void **cx) {
    (void)window;
    (void)cx;
    for (int i = 0; i < PICTURES; i++) {
        struct picture *p = &pictures[i];
        long long now = oncord_now_ms();
        if (!p->address || p->image) continue;
        if (!p->since) p->since = now;
        if (now - p->since > PICTURE_WAIT_MS) continue;
        static onk_buf div;
        uint8_t *s = onk_div(div), any[32] __attribute__((aligned(16)));
        void *picture = s ? view_picture(p->address, PICTURE_SIDE, 0) : NULL;
        if (!picture) return;
        onk_place(s, PICTURE_AT - 100.0f * (float)i, 0, ZOOMED(PICTURE_SIDE), ZOOMED(PICTURE_SIDE), 0, NULL);
        if (nh_element(any, "oncord-picture", picture, onk_no_clicks)) return;
        ((onk_push_fn)NATIVE_AT(onk_b, ONK_CHILDREN_PUSH))(div + ONK_DIV_CHILDREN, any);
        onk_any(any, div);
        onk_vec_front(v, any);
    }
}

// After the plugins: they bring in the overlay list and the pictures in it
static void install_pictures(void) {
    pictures_can = nitro_on && onk_b && onk_pictures && !pi_use() && !ov_on_list(onk_b, ONK_OVERLAYS, picture_list_cb);
    if (pictures_can) pi_take = picture_take;
    LOG("QuickCSS: %s\n", pictures_can ? "your own picture can be behind Discord" : "no pictures behind Discord in this version");
}
#else
static void install_pictures(void) {}
#endif
