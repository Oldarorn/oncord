# SPDX-License-Identifier: GPL-3.0-or-later
"""Themes as a line of plain text: docs/theme-codes.md. They come from strangers, so what is read is only names of the
tables below and numbers. Keep it free of anything that can reach files, settings or the network: tests/test_theme_codes.py
checks its imports. Names here never change their meaning, as people keep their themes."""

import re

START = "oncord-theme"
MOST_TEXT = 4000  # letters looked at, as long as a message can be
BASES = {"dark": 1, "light": 2, "darker": 3, "midnight": 4}  # Discord's own themes (clock.DARK to MIDNIGHT)
COLOURS = ("chat", "lists", "panel", "bar", "text", "faded", "links", "buttons", "mentions")
ALL = "all"  # a gradient behind all of Discord
EITHER = ("servers", "channels", "account", "messages", "members", "threads")  # a colour or a gradient
DIRECTIONS, USUAL = (180, 90, 135, 45), 135

# where a link's address and title, or a spoiler, begin: chat doesn't show them, so nothing from there on counts
_HIDDEN = re.compile(r"\]\(|\|\|")
_CODE_NAME = re.compile(r"```[a-z0-9_+.#-]+\n")  # nor the language of a code block
_WORD = re.compile(r"[a-z0-9=#/-]+")
_PART = re.compile(r"([a-z]+)=(#?[0-9a-f]{6}(?:-#?[0-9a-f]{6}){0,3})(?:/([0-9]{1,3}))?")


def _read_part(word):
    m = _PART.fullmatch(word)
    if not m:
        return {}
    name, codes = m[1], tuple(int(code.lstrip("#"), 16) for code in m[2].split("-"))
    if len(codes) == 1:
        return {name: (codes, None)} if name in COLOURS or name in EITHER else {}
    turn = int(m[3] or USUAL)
    return {name: (codes, turn if turn in DIRECTIONS else USUAL)} if name == ALL or name in EITHER else {}


def read(text):
    """(number of Discord's theme below it or None, {name: (its 0xRRGGBB colours, a gradient's direction or None)}) of
    the first theme in a text that has any colours. Without colours if none has, None if there is no theme."""
    text = _CODE_NAME.sub(" ", _HIDDEN.split(text[:MOST_TEXT].lower(), maxsplit=1)[0])
    text = " ".join(word for word in text.split() if "://" not in word).replace(" =", "=").replace("= ", "=")
    words = [word.strip("-/") for word in _WORD.findall(text)]
    found = None
    for word, after in zip(words, [*words[1:], ""], strict=False):
        if word == START:
            if found and found[1]:
                break
            found = (BASES.get(after), {})
        elif found:
            found[1].update(_read_part(word))
    return found


def write(base, parts):
    """The other way round."""
    words = [START, *(name for name, number in BASES.items() if number == base)]
    for name in (ALL, *COLOURS, *EITHER):
        if name in parts:
            codes, turn = parts[name]
            way = f"/{turn}" if turn not in (None, USUAL) else ""
            words.append(f"{name}={'-'.join(f'#{code:06x}' for code in codes)}{way}")
    return " ".join(words)
