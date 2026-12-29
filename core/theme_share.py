# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy Theme, Paste Theme and Undo on the Themes page, and "Use This Theme" in the menu of a message with a theme in it.
Nothing here asks or sends Discord anything, and only a click uses a theme. No text from one is ever shown, logged or
saved: only numbers, checked here once more."""

import itertools
import sys
import threading
import time

import backgrounds
import colours
import gradients
import theme_codes
from shades import CHAT, OVER_CHAT, contrast, lighter
from theme_files import paused, resume

import clock
import menus
import notices
import oncord_native
import phoenix_fit
import plugin_loader
import themes
from desktop import copy_text, paste_text
from discord_data import top_messages
from logs import log, what
from plugin_tools import Recent

# In QuickCSS's settings: the looks to go back to, the newest last. "then": the look that took its place, to notice when
# the user changed that one since. "back": an undo put it there
UNDO = "theme_undo"
MOST_UNDO = 10
_KEYS = (colours.KEY, colours.GRADIENT, colours.PART_GRADIENTS)
MENU = "MessageMenuAPI"  # menu entries need a plugin that is on, and without this one there are none
KEEP = 500  # messages with a theme
SECONDS = 60  # how long the page shows what a button did

COPIED = "Copied. Paste it into a message to share it"
NOTHING = "There is nothing to copy yet. Pick a colour or a gradient first"
SWITCHED_OFF = 'Your colours are switched off. Switch on "Use my colours" first'
NO_THEME = "There is no oncord theme in your clipboard. Copy one first"
EMPTY = "This theme has no colours that oncord knows. Nothing was changed"
SAME = "You already have this theme"
NOT_HERE = "Themes don't work with this Discord version yet. They come back with an oncord update"
NOT_SAVED = "Your settings can't be saved. Nothing was changed"
HARD = "Some text would be hard to read or to tell apart with this theme. To use it anyway, click again"
TOO_HARD = "This theme would hide menus or warnings. Nothing was changed"
EDITED = "This message was edited. To use the theme that is in it now, click again"
BACK = "Your old look is back"
BACK_CHANGED = f"{BACK}. Undo again brings your changes back"
CHANGES_BACK = "Your changes are back"
NO_UNDO = "There is nothing to undo"
CANNOT = "oncord can't work out these colours. Nothing was changed"

DOUBLE = 1.5  # seconds in which a second click belongs to the first
ASK_FOR = 60
_asked = {"about": None, "since": 0.0}
_undone = {"text": "", "since": -DOUBLE}
_status = {"text": "", "until": 0.0}
_found = Recent(KEEP)  # message id -> (its theme, or None once an edit took it away; was it edited?)
_found_lock = threading.Lock()


def look():
    """What shows of the saved look, as theme_codes.read() has it."""
    whole = colours.gradient()
    parts = {
        part: ((int(code, 16),), None)
        for part, code in colours.picked().items()
        if not (whole and part in colours.BEHIND)
    }
    for part in (theme_codes.ALL, *colours.ONLY):
        own = whole if part == theme_codes.ALL else colours.gradient(part)
        if own:
            parts[part] = (tuple(int(code, 16) for code in own["colours"]), own["angle"])
    return parts


def _checked(parts):
    """Again, whatever theme_codes did: only parts, numbers of colours and directions that the Themes page has too."""
    out = {}
    for part in (theme_codes.ALL, *colours.PARTS, *colours.ONLY):
        codes, turn = parts.get(part, ((), None))
        if not all(type(code) is int and 0 <= code <= 0xFFFFFF for code in codes):
            continue
        if len(codes) == 1 and part != theme_codes.ALL:
            out[part] = (tuple(codes), None)
        elif part not in colours.PARTS and gradients.FEWEST <= len(codes) <= gradients.PICKS:
            if type(turn) is int and str(turn) in gradients.DIRECTIONS:
                out[part] = (tuple(codes), turn)
    return out


def _as_saved(parts):
    blends, picks = {}, {}
    for part, (codes, turn) in parts.items():
        own = [f"{code:06x}" for code in codes]
        if turn is None:
            picks[part] = own[0]
        else:
            name = next((k for k, (_label, _angle, codes_) in gradients.SETS.items() if codes_.split() == own), "")
            blends[part] = {"set": name, "angle": turn, "colours": own}
    whole = blends.pop(theme_codes.ALL, None)
    return {colours.KEY: picks, colours.GRADIENT: whole, colours.PART_GRADIENTS: blends}


def _listed(parts):
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _left_out():
    """What of the look isn't in the text, as a sentence."""
    css = plugin_loader.find(colours.PLUGIN).state["colors"] or set(themes.enabled()) & set(themes.files())
    parts = ["picture"] if any("file" in p for p in backgrounds.pictures().values()) else []
    parts += ["CSS"] if css else []
    parts += ["ClientTheme colours"] if plugin_loader.is_on("ClientTheme") else []
    return f". Your {_listed(parts)} {'is' if parts in (['picture'], ['CSS']) else 'are'}n't in it" if parts else ""


def _clipboard_problem():
    if sys.platform.startswith("linux"):
        return "It needs wl-clipboard or xclip"
    return "Couldn't reach the clipboard"


def copy():
    now = look()
    if not now:
        return NOTHING
    if not plugin_loader.is_on(colours.PLUGIN):
        return SWITCHED_OFF
    # as code, so chat never takes a "#" for a channel
    if not copy_text(f"`{theme_codes.write(clock.theme(), now)}`"):
        return f"Not copied. {_clipboard_problem()}"
    return COPIED + _left_out()


def _undos():
    kept = colours.saved(UNDO)
    return [old for old in kept if isinstance(old, dict)] if isinstance(kept, list) else []


def can_undo():
    return bool(_undos())


def _present():
    return {key: value for key in _KEYS if (value := colours.saved(key))} | {"on": plugin_loader.is_on(colours.PLUGIN)}


def _put(state, undos):
    """Makes it the look, in one go. False if it can't be saved."""
    if len(undos) > MOST_UNDO:  # the oldest is the user's own first look
        kept = undos[1 - MOST_UNDO :]
        then = {key: value for key, value in kept[0].items() if key in (*_KEYS, "on")}
        undos = [{**undos[0], "then": then}, *kept]
    was_on, on = plugin_loader.is_on(colours.PLUGIN), state["on"]
    try:
        resume()  # colours switched off with "no-themes"
        colours.save_all({**{key: state.get(key) for key in _KEYS}, UNDO: undos}, on)
    except OSError as e:
        log.warning("themes: a look wasn't saved: %s", what(e))
        return False
    try:
        if on:
            colours.switch_on() if was_on else colours.switch(True)
        elif was_on:
            colours.switch_off()
    except OSError as e:  # it's saved, and QuickCSS tries again by itself
        log.warning("themes: a look isn't drawn yet: %s", what(e))
    return True


def _count(n, name):
    return [f"{n} {name}{'' if n == 1 else 's'}"] if n else []


def _fitted(base, parts):
    """A theme made on a dark Discord brings the dark with it to a light one, and the other way round. So does one that
    couldn't be read after a switch, which Discord can also make by itself, with the computer."""
    now = clock.theme() or base or clock.DARKER
    base = base if base in USUAL["chat"] else now
    other = (base == clock.LIGHT) != (now == clock.LIGHT)
    if theme_codes.ALL in parts or not (other or hard_to_read(_as_saved(parts))):
        return parts
    return {part: ((USUAL[part][base if other else now],), None) for part in colours.BEHIND} | parts


def _said_yes(about):
    """Was the same asked before? The second half of a double click is no answer."""
    since = time.monotonic() - _asked["since"]
    if _asked["about"] != about or since >= ASK_FOR:
        _asked.update(about=about, since=time.monotonic())
        return False
    if since < DOUBLE:
        return False
    _asked["about"] = None
    return True


def use(theme, back="Undo brings your old look back"):
    """Puts a theme (theme_codes.read()) in the place of the user's look. The text to show. back: how to undo it"""
    if phoenix_fit.is_off(colours.PLUGIN):
        return NOT_HERE
    base, given = theme[0], _checked(theme[1])
    if not given:
        return EMPTY
    with backgrounds.lock:
        try:  # all of it, before anything is saved
            parts = _fitted(base, given)
            state = {key: value for key, value in _as_saved(parts).items() if value} | {"on": True}
            hidden = hard_to_read(state)
        except Exception as e:
            log.warning("themes: a look can't be drawn: %s", type(e).__name__)
            return CANNOT
        if look() in (parts, given) and plugin_loader.is_on(colours.PLUGIN) and not paused():
            return SAME
        if hidden == TOO_HARD or (hidden and not _said_yes(parts)):
            return hidden
        if not _put(state, [*_undos(), {**_present(), "then": state}]):
            return NOT_SAVED
        _undone["since"] = -DOUBLE
    _changed()
    blends = sum(turn is not None for _codes, turn in given.values())
    text = _listed(_count(len(given) - blends, "colour") + _count(blends, "gradient"))
    return f"Theme applied: {text}. {back}"


def undo():
    with backgrounds.lock:
        if time.monotonic() - _undone["since"] < DOUBLE:
            return _undone["text"]
        kept = _undos()
        if not kept:
            return NO_UNDO
        old, now = kept.pop(), _present()
        state, text = {key: old[key] for key in _KEYS if old.get(key)} | {"on": old.get("on") is not False}, BACK
        if old.get("back"):
            kept.append({**now, "then": state})
            text = CHANGES_BACK
        elif old.get("then") != now:  # changed since: nothing made by hand is lost
            kept.append({**now, "back": True})
            text = BACK_CHANGED
        if not _put(state, kept):
            return NOT_SAVED
        _undone.update(text=text, since=time.monotonic())
    _changed()
    return text


# Discord's own colours, by clock.theme()
USUAL = {
    part: dict(zip((clock.DARK, clock.LIGHT, clock.DARKER, clock.MIDNIGHT), own, strict=True))
    for part, own in {
        "chat": (0x323339, 0xFBFBFB, 0x1A1A1E, 0x000000),
        "lists": (0x2C2D32, 0xF3F3F4, 0x121214, 0x000000),
        "panel": (0x36373E, 0xFBFBFB, 0x202024, 0x000000),
        "bar": (0x393A41, 0xFFFFFF, 0x222327, 0x101013),
        "text": (0xEFEFF1, 0x2E2E34, 0xEFEFF1, 0xEFEFF1),
        "faded": (0x81828A, 0x666770, 0x81828A, 0x81828A),
        "links": (0x4D96EE, 0x006DD4, 0x4D96EE, 0x4D96EE),
        "mentions": (0xA9BBFF, 0x2E3C88, 0xA9BBFF, 0xA9BBFF),
        "red": (0xF87E7A, 0xB92733, 0xF87E7A, 0xF87E7A),
        "badge": (0xD22D39,) * 4,
    }.items()
}
_MENUS, _NOTICES, _SETTINGS = "background-surface-higher", "background-base-lowest", "background-secondary-alt"
_BEHIND = {CHAT: "chat", _NOTICES: "lists", "chat-background-default": "bar"}  # the rest go with the panel
_IN_CHAT = (CHAT, "&main", "&thread")
_PANELS = ("background-base-low", "&panel")
_LISTS = (_NOTICES, "&rail", "&sidebar")
# (text, whose usual colour it has, least contrast, what lies behind it)
# Without these a theme can't be undone, or hides a warning: a second click doesn't help
_NEEDED = (
    ("interactive-text-default", "faded", 2.5, (_MENUS,)),
    ("interactive-text-active", "text", 3, (_MENUS,)),
    ("text-strong", "text", 3, (_NOTICES, _SETTINGS)),
    ("text-muted", "faded", 2.5, (_NOTICES, _SETTINGS)),
    ("text-feedback-critical", "red", 2.5, (_MENUS, *_IN_CHAT, _SETTINGS)),
    ("control-critical-secondary-text-default", "red", 2.5, (_MENUS, CHAT, _SETTINGS)),
)
# The Themes page warns about the same (colour_hint() in preload/ui/colours.c)
_WANTED = (
    ("text-default", "text", 3, (*_IN_CHAT, *_PANELS, "&members", "chat-background-default")),
    ("text-muted", "faded", 2, (*_IN_CHAT, *_PANELS, "&members")),
    ("interactive-text-default", "faded", 2, (*_IN_CHAT, *_PANELS)),
    ("channels-default", "faded", 2, (*_LISTS, "&members")),
    ("text-strong", "text", 3, _LISTS),  # the server's name, unread channels
    ("icon-muted", "faded", 2, (*_LISTS, *_IN_CHAT)),  # the buttons at the top
    ("channel-text-area-placeholder", "faded", 2, ("chat-background-default",)),
    ("badge-notification-background", "badge", 1.5, _LISTS),
    ("text-link", "links", 2, _IN_CHAT),
    ("mention-foreground", "mentions", 2, _IN_CHAT),
)
# What has to look different: (text, whose usual colour it has, the other one, whose)
_APART = (
    ("text-default", "text", "text-feedback-critical", "red"),
    ("interactive-text-default", "faded", "text-feedback-critical", "red"),
    ("text-link", "links", "text-default", "text"),
)
NEAR = 50  # of 442 from black to white


def _near(a, b):
    return sum(((a >> at & 0xFF) - (b >> at & 0xFF)) ** 2 for at in (16, 8, 0)) < NEAR**2


def _drawn(token, palette, theme):
    """The colours that lie behind text there: one, or a gradient's, with those halfway between."""
    piece = palette.get("@" + token)
    if piece and piece.own == palette.get(token):
        rgbs = [rgb for rgb, _at in piece.stops]
        if token[0] == "&":
            text = palette.get("text-default", USUAL["text"][theme] << 8) >> 8
            rgbs = [gradients.fitting(rgb, text) for rgb in rgbs]
        return rgbs + [gradients.middle(((a, 0), (b, 100))) for a, b in itertools.pairwise(rgbs)]
    if token in palette:
        return [palette[token] >> 8]
    if token == _MENUS:
        return [lighter(USUAL["chat"][theme] << 8, OVER_CHAT[_MENUS]) >> 8]
    return [] if token[0] == "&" else [USUAL[_BEHIND.get(token, "panel")][theme]]


def hard_to_read(state):
    """What to say if text would be nearly gone somewhere with this look, in any of Discord's own themes, else None.
    Raises if it can't be drawn."""
    blends, whole = state.get(colours.PART_GRADIENTS) or {}, state.get(colours.GRADIENT)
    picks = colours.tokens(state.get(colours.KEY) or {}, lambda part=None: blends.get(part) if part else whole)
    plugin = plugin_loader.find(colours.PLUGIN)
    palette = plugin.with_picks(picks)
    plugin.palette_text(palette)

    def shown(token, usual, theme):
        return palette[token] >> 8 if token in palette else USUAL[usual][theme]

    for pairs, said in ((_NEEDED, TOO_HARD), (_WANTED, HARD)):
        for (text, usual, least, places), theme in itertools.product(pairs, USUAL["chat"]):
            words = shown(text, usual, theme)
            if any(contrast(words, rgb) < least for token in places for rgb in _drawn(token, palette, theme)):
                return said
    for (a, usual_a, b, usual_b), theme in itertools.product(_APART, USUAL["chat"]):
        if usual_a == "links" and not {"links", "text"} & (state.get(colours.KEY) or {}).keys():
            continue  # oncord made it lighter itself, to fit a gradient
        if _near(shown(a, usual_a, theme), shown(b, usual_b, theme)):
            return HARD
    return None


def _changed():
    oncord_native.write_state()
    with _found_lock:
        ids = list(_found)
    menus.menu_update("message", *ids)


def _has_theme(mid):
    known = _found.get(mid)
    return bool(known and known[0])


def on_message(msg, edited=False):
    """Remembers a theme, before anything asks for the menu. edited: Discord says so"""
    text = msg.get("content")
    if not isinstance(text, str):
        return
    theme, mid = theme_codes.read(text), str(msg.get("id"))
    theme = theme if theme and theme[1] else None
    with _found_lock:
        known = _found.get(mid)
        if (known[0] if known else None) == theme:
            return
        # a menu could be open since before the edit
        _found[mid] = (theme, edited or known is not None)
    menus.menu_update("message", mid)


def on_dispatch(event, d):
    if event in ("MESSAGE_CREATE", "MESSAGE_UPDATE") and isinstance(d, dict):
        on_message(d, event == "MESSAGE_UPDATE")


def on_answer(data):
    for msg in top_messages(data):
        on_message(msg)


def _from_message(_channel, mid):
    with backgrounds.lock, _found_lock:
        theme, edited = _found.get(mid) or (None, False)
        if theme and edited:
            if not _said_yes((mid, theme)):
                return EDITED
            _found[mid] = (theme, False)
    if not theme:
        return "oncord doesn't know this message any more. Open its channel again"
    return use(theme, "To go back, click Undo Theme in the same menu")


def paste():
    text = paste_text(theme_codes.MOST_TEXT)
    if text is None:
        return f"oncord can't read your clipboard. {_clipboard_problem()}"
    theme = theme_codes.read(text)
    return use(theme) if theme else NO_THEME


def _press(run):
    text = run()
    _status.update(text=text, until=time.monotonic() + SECONDS)
    oncord_native.write_state()
    notices.show_notice("Themes", text)  # the page only redraws when something moves on it


def press(run):
    """A button of the page. Reading the clipboard can take a moment."""
    threading.Thread(target=_press, args=(run,), daemon=True, name="oncord-theme").start()


def rows(part):
    """For the page (core/settings_page.py)."""
    said = _status["text"] if time.monotonic() < _status["until"] else ""
    return [(part, "status", "text", said, "", "", ()), (part, "undo", "text", "1" if can_undo() else "0", "", "", ())]


def start():
    menus.message_menu(MENU, "use-theme", "Use This Theme", _from_message, "PaintPalette", when=_has_theme)
    menus.message_menu(
        MENU,
        "undo-theme",
        "Undo Theme",
        lambda *_ids: undo(),
        "Refresh",
        when=lambda mid: _has_theme(mid) and can_undo(),
    )
