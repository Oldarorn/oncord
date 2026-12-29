# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts from other people, on their way to Phoenix's side or into oncord's own sentences."""

import re

# half a surrogate pair can't be written to a file
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]+")
_CONTROL_BUT_SEP = re.compile("[\x00-\x0a\x0d-\x1d\x7f-\x9f\u2028\u2029\ud800-\udfff]+")

# These turn the text around them, or can't be seen. The two joiners (200c, 200d) stay, for emojis and Persian. The last
# part is what the flags of England, Scotland and Wales are made of: it stays after the black flag only.
_MARKS = re.compile(
    "(\U0001f3f4[\U000e0020-\U000e007f]+)"
    "|[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u206f\u3164\ufeff\uffa0\ufff9-\ufffb"
    "\U000e0000-\U000e007f]"
)
_RTL = "\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefe\U00010800-\U00010fff\U0001e800-\U0001efff"
_RTL_PART = re.compile(f"[{_RTL}](?:[^A-Za-z{_RTL}]*[{_RTL}])*")


def one_line(text, sep=False):
    """sep: keep \\v, \\f, \\x1e and \\x1f, which part the fields of some lines."""
    return (_CONTROL_BUT_SEP if sep else _CONTROL).sub(" ", str(text))


def unmarked(text):
    return _MARKS.sub(lambda m: m[1] or "", str(text))


def settled(text):
    """A sentence with names in it: none of them can turn around or hide the rest. Arabic and Hebrew read as they
    should, each part between two marks that keep it to itself."""
    return _RTL_PART.sub("\u2068\\g<0>\u2069", unmarked(text))
