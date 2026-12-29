# SPDX-License-Identifier: GPL-3.0-or-later
"""The colours picked under Your Colours on the Themes page. They win over quickcss.css, which wins over themes, which
win over ClientTheme."""

import functools

import backgrounds
import gradients
from shades import contrast, fill_in

import plugin_loader
import settings_store
from logs import log, what
from plugin_settings import read_colour

PLUGIN = "QuickCSS"
KEY = "colours"
OVER = "partsOver"  # saved by an oncord where single parts go over a gradient (start())
PART_GRADIENTS = "gradients"  # {a key of ONLY: as in GRADIENT}
GRADIENT = "gradient"  # {"set": "aurora", "angle": 135, "colours": ["0b3038", ...]}, beside "colours"

# part -> (name, description, the token whose colour its square shows, {token: opacity})
_SOLID = 0xFF


def _solid(*tokens):
    return dict.fromkeys(tokens, _SOLID)


STATES = ("default", "hover", "active")
PARTS = {
    "chat": (
        "Chat",
        "Behind the messages and the member list",
        "background-base-lower",
        _solid("background-base-lower", "chat-background"),
    ),
    "lists": (
        "Server and channel lists",
        "The two columns on the left",
        "background-base-lowest",
        _solid("background-base-lowest", "channel-background-default"),
    ),
    "panel": (
        "Your account panel",
        "Your name in the bottom left corner, and Settings",
        "background-base-low",
        _solid("background-base-low", "background-secondary-alt"),
    ),
    "bar": (
        "Chat bar",
        "Where you type your messages",
        "chat-background-default",
        _solid("chat-background-default", "channeltextarea-background", "redesign-chat-input-background"),
    ),
    "text": (
        "Text",
        "Messages, names and titles",
        "text-default",
        _solid(
            "text-default",
            "text-strong",
            "icon-strong",
            "input-text-default",
            "interactive-text-active",
            "interactive-text-hover",
            "interactive-icon-active",
            "interactive-icon-hover",
            "redesign-channel-name-text",
            *(f"control-secondary-{what}-{state}" for what in ("text", "icon") for state in STATES),  # grey buttons
            "control-icon-only-icon-active",
            "control-icon-only-icon-hover",
        ),
    ),
    "faded": (
        "Faded text",
        "Times, channel names and small print",
        "text-muted",
        _solid(
            "text-muted",
            "text-subtle",
            "icon-muted",
            "icon-subtle",
            "channels-default",
            "channel-icon",
            "chat-text-muted",
            "channel-text-area-placeholder",
            "control-icon-only-icon-default",
            "input-placeholder-text-default",
            "interactive-text-default",
            "interactive-icon-default",
            "redesign-channel-name-muted-text",
        ),
    ),
    "links": ("Links", "Web addresses in messages", "text-link", _solid("text-link", "icon-link")),
    "buttons": (
        "Buttons and highlights",
        "Main buttons, and switches that are on",
        "background-brand",
        _solid(
            "background-brand",
            "control-primary-background-default",
            "switch-background-selected-default",
            "checkbox-background-selected-default",
            "radio-background-selected-default",
        ),
    ),
    "mentions": (
        "Mentions",
        "Your @name, and messages that mention you",
        "mention-foreground",
        {
            "mention-foreground": _SOLID,
            "mention-background": 0x33,
            "message-mentioned-background-default": 0x1A,
            "message-mentioned-background-hover": 0x26,
        },
    ),
}

# One part of Discord alone: key -> (name, description, the part whose colour it shares otherwise, its regions)
ONLY = {
    "servers": ("Server list", "On the far left. Its colour is also in the bar at the top", "lists", ("&rail",)),
    "channels": ("Channel list", "Also your direct messages", "lists", ("&sidebar",)),
    "account": ("Your account panel", "Your name in the bottom left corner", "panel", ("&panel",)),
    "messages": ("Chat", "Also Friends and a forum's list of posts", "chat", ("&main", "&header")),
    "members": ("Member list", "On the right in servers and group chats", "chat", ("&members",)),
    "threads": ("Threads", "Threads and forum posts that are open beside the chat", "chat", ("&thread",)),
}

BEHIND = ("chat", "lists", "panel", "bar")  # where a gradient is drawn instead

# set -> (name, its colours in the order of PARTS), made for Discord's dark themes
SETS = {
    "midnight": ("Midnight", "14172b 0d0f1f 1a1e38 20254a e6e8f5 9aa0c4 7fb2ff 4b5bd6 f2c14e"),
    "forest": ("Forest", "16241c 0f1a14 1c2e24 24392d e8f1ea 9db8a6 7fd1a0 2f7d4f e6c35c"),
    "rose": ("Rose", "2b1a22 1f1218 36212b 432936 f8e9ee c9a3b1 ff9ebc b8436b ffc2d4"),
    "ocean": ("Ocean", "0f2530 0a1a23 15313f 1b3d4e e4f2f7 93b7c6 62c8f2 1f7a9e ffd27a"),
    "cocoa": ("Cocoa", "261d18 1a1410 31261f 3d3027 f3eae2 bda695 f0b27a a0623a f5cf7a"),
}


def set_colours(name):
    return dict(zip(PARTS, SETS[name][1].split(), strict=True))


def saved(key):
    config = settings_store.settings().get("config")
    own = config.get(PLUGIN) if isinstance(config, dict) else None
    return own.get(key) if isinstance(own, dict) else None


def picked():
    own = saved(KEY)
    out = {}
    for part in (*PARTS, *ONLY) if isinstance(own, dict) else ():
        try:
            out[part] = read_colour(own.get(part, ""))
        except ValueError:
            pass
    return out


def gradient(where=None):
    """The one behind all of Discord, or one part's own."""
    own = saved(PART_GRADIENTS if where else GRADIENT)
    own = own.get(where) if where and isinstance(own, dict) else own
    try:
        angle, codes = str(own["angle"]), [read_colour(code) for code in own["colours"]]
        if angle in gradients.DIRECTIONS and all(codes) and gradients.FEWEST <= len(codes) <= gradients.PICKS:
            return {"set": str(own.get("set") or ""), "angle": int(angle), "colours": codes}
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return None


def start():
    """Once: until v0.2.8 a gradient behind all of Discord hid the colours of single parts, so they were forgotten. Now
    they would be on top of it. Any later pick is meant to be."""
    if saved(OVER) or not gradient():
        return
    own = picked()
    if own.keys() & ONLY.keys():
        try:
            save({part: code for part, code in own.items() if part not in ONLY})
        except OSError as e:
            log.warning("colours: the hidden ones weren't dropped: %s", what(e))


def save_all(values, on=None):
    """{key: value}, an empty value for none. on: QuickCSS's switch. All at once, so nothing shows half of it."""

    def change(data):
        if on is not None:
            data.setdefault("plugins", {})[PLUGIN] = on
        for name in ("config", PLUGIN):
            if not isinstance(data.get(name), dict):
                data[name] = {}
            data = data[name]
        data[OVER] = True
        for key, value in values.items():
            data.pop(key, None)
            if value:
                data[key] = value

    settings_store.edit_settings(change)


def save(value, key=KEY):
    save_all({key: value})


def _save_gradient(value, where=None):
    if where:
        kept = {k: own for k in ONLY if k != where and (own := gradient(k))}
        save(kept | ({where: value} if value else {}), PART_GRADIENTS)
    else:
        save(value, GRADIENT)


def _shade(rgb, light):
    return sum(min(255, round((rgb >> at & 0xFF) * light)) << at for at in (0, 8, 16))


def _stops(codes):
    return gradients.spread([[int(code, 16), None] for code in codes])


@functools.lru_cache(maxsize=1)
def _gradient_tokens(angle, codes, own):  # cached: QuickCSS asks twice a second
    return gradients.layer(angle, _stops(codes), dict(own))


def _part_tokens(own, blend):
    """Those of single parts, which go over what all of Discord has. A gradient goes over a colour."""
    out = {}
    for where, (_name, _text, _part, regions) in ONLY.items():
        drawn = blend(where)
        if drawn:
            stops = _stops(drawn["colours"])
            rgba = gradients.middle(stops) << 8 | _SOLID
            out.update(dict.fromkeys(regions, rgba))
            out.update({"@" + region: gradients.Slice(rgba, drawn["angle"], stops) for region in regions})
        elif where in own:
            out.update(dict.fromkeys(regions, int(own[where], 16) << 8 | _SOLID))
    return out


def tokens(own=None, blend=gradient):
    """{Phoenix token: 0xRRGGBBAA} of the picked colours, or of others."""
    own = picked() if own is None else own
    return _shared_tokens(own, blend()) | _part_tokens(own, blend)


def _shared_tokens(own, under):
    out = {}
    for part, code in own.items():
        if part in ONLY or (under and part in BEHIND):
            continue
        rgb = int(code, 16)
        out.update({token: rgb << 8 | alpha for token, alpha in PARTS[part][3].items()})
        if part == "buttons":  # darker under the mouse
            on_it = 0xFFFFFF if contrast(rgb, 0xFFFFFF) >= 3 else 0x111111
            for state, light in (("default", 1), ("hover", 0.85), ("active", 0.75)):
                out[f"control-primary-background-{state}"] = _shade(rgb, light) << 8 | _SOLID
                out[f"control-primary-text-{state}"] = out[f"control-primary-icon-{state}"] = on_it << 8 | _SOLID
            for what in ("switch", "checkbox", "radio"):
                out[f"{what}-background-selected-hover"] = _shade(rgb, 0.85) << 8 | _SOLID
    if under:
        return dict(_gradient_tokens(under["angle"], tuple(under["colours"]), tuple(out.items())))
    return fill_in(out)


def _gradient_rows(part, now, before=""):
    sets = [("", "None"), *((k, v[0]) for k, v in gradients.SETS.items())]
    key = before + GRADIENT
    out = [(part, key, "select", (now["set"] or "own") if now else "", "Gradient", "", sets)]
    if now:
        counts = [(str(n), str(n)) for n in range(gradients.FEWEST, gradients.PICKS + 1)]
        ways = list(gradients.DIRECTIONS.items())
        out.append((part, f"{key}_angle", "select", str(now["angle"]), "Direction", "", ways))
        out.append((part, f"{key}_count", "select", str(len(now["colours"])), "How many colours", "", counts))
        for i, code in enumerate(now["colours"]):
            out.append((part, f"{key}{i + 1}", "color", code, f"Colour {i + 1}", "", [("default", code)]))
    return out


def _only_rows(part, shown, on):
    """Each part's: its colour, "members:gradient" and so on. Without a pick the square shows what a theme or the CSS
    file gives the part, else the colour it shares."""
    plugin = plugin_loader.find(PLUGIN)
    drawn = (plugin and plugin.state["merged"]) or {}
    pictures = backgrounds.pictures()
    for where, (name, text, shares, regions) in ONLY.items():
        plain = regions[0] in drawn and "@" + regions[0] not in drawn
        otherwise = ("default", f"{drawn[regions[0]] >> 8:06x}") if plain else ("token", PARTS[shares][2])
        yield (part, where, "color", shown.get(where, ""), name, text, [otherwise])
        yield from _gradient_rows(part, gradient(where) if on else None, where + ":")
        yield from backgrounds.rows(part, on, where, where + ":")
        if on and (where in shown or gradient(where) or where in pictures):
            yield (part, where + ":reset", "select", "", "Reset", "", [("all", "Reset This Part")])


def rows(part):
    """The section's lines for native-state.txt, as settings of `part` (core/settings_page.py)."""
    colours, on = picked(), plugin_loader.is_on(PLUGIN)
    under, single = gradient(), any(gradient(where) for where in ONLY)
    shown = colours if on else {}
    current = next((name for name in SETS if set_colours(name) == shown and not under and not single), "")
    out = [(part, "set", "select", current, "Ready-made colours", "", [(k, v[0]) for k, v in SETS.items()])]
    out += backgrounds.rows(part, on)
    out += _gradient_rows(part, under if on else None)
    if colours or under or single or backgrounds.pictures():
        text = "Switch this off to see Discord without them. They are kept."
        out.append((part, "on", "bool", on, "Use my colours", text, ()))
    for key, (name, text, token, _tokens) in PARTS.items():
        if not (under and on and key in BEHIND):
            out.append((part, key, "color", shown.get(key, ""), name, text, [("token", token)]))
    return [*out, *_only_rows(part, shown, on)]


def change(key, value):
    """A click in the section. An empty value goes back to neither colour nor set. Picking one switches QuickCSS
    on."""
    with backgrounds.lock:  # not in the middle of a theme that is being used
        _change(key, value)


def _change(key, value):
    if key == "on":
        switch(value == "1")
        return
    where, colon, what = key.rpartition(":")
    if colon and where not in ONLY:
        raise ValueError("no such part")
    if what in ("picture", "strength"):
        backgrounds.change(where or backgrounds.WINDOW, what, value)
        if value == "choose":
            return
    elif where and what == "reset":
        save({k: code for k, code in picked().items() if k != where})
        _save_gradient(None, where)
        backgrounds.remove(where)
    elif what.startswith(GRADIENT):
        _change_gradient(what, value, where)
    elif key == "set" and (value in SETS or not value):
        save(None, GRADIENT)
        save(None, PART_GRADIENTS)
        save(set_colours(value) if value else {})
    elif key in PARTS or key in ONLY:
        colours = picked()
        colours.pop(key, None)
        if value:
            colours[key] = read_colour(value)
            if key in ONLY:  # else it wouldn't show
                _save_gradient(None, key)
        save(colours)
    else:
        raise ValueError("no such colour")
    if value and value != "remove" and what != "reset":
        switch_on()
    else:
        _apply()


def _change_gradient(key, value, where):
    """key: the set, "gradient_angle", "gradient_count", or "gradient1" and so on."""

    def of_set(name):
        _label, angle, codes = gradients.SETS.get(name) or gradients.SETS["aurora"]
        return {"set": name, "angle": angle, "colours": codes.split()}

    now = gradient(where)
    if key == GRADIENT and (value in gradients.SETS or not value):
        _save_gradient(of_set(value) if value else None, where)
        return
    if not now:
        raise ValueError("no gradient")
    codes, own = now["colours"], of_set(now["set"])["colours"]
    if key == "gradient_angle" and value in gradients.DIRECTIONS:
        now["angle"] = int(value)
    elif key == "gradient_count" and value.isascii() and value.isdigit() and int(value) <= gradients.PICKS:
        while len(codes) < int(value):
            codes.append(own[len(codes)] if len(codes) < len(own) else f"{gradients.another(int(codes[-1], 16)):06x}")
        now["colours"] = codes[: max(int(value), gradients.FEWEST)]
    elif key in [f"{GRADIENT}{i + 1}" for i in range(len(codes))]:
        i = int(key[len(GRADIENT) :]) - 1
        codes[i] = read_colour(value) if value else own[min(i, len(own) - 1)]
    else:
        raise ValueError("no such part of a gradient")
    _save_gradient(now, where)


def switch_on():
    """After something new was picked."""
    if plugin_loader.is_on(PLUGIN):
        _apply()
    else:
        switch(True)


def switch_off():
    switch(False)


def switch(on):
    import plugin_switch  # circular

    plugin_switch.set_plugin(PLUGIN, on)
    _apply()


def _apply():
    """Now, not at QuickCSS's next look."""
    plugin = plugin_loader.find(PLUGIN)
    if plugin is not None:
        plugin.sync()
