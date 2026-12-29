# SPDX-License-Identifier: GPL-3.0-or-later
"""The badge on Discord's icon counts only the account on the screen. The others stay connected, and nothing of theirs
is marked as read. native.c changes the badge; this tells it which account is on the screen."""

import chat_rows
from oncord_api import this_account

NAME = "ActiveAccountBadge"
DESCRIPTION = "Counts only the account on the screen in the badge on Discord's icon"
CATEGORY = "Appearance"
NATIVE = True
RESTART_NEEDED = False
SYSTEMS = ("windows",)  # not ported to the others yet

FILE = chat_rows.ChatFile("active-badge")


def on_send(op, d):
    """Phoenix says "active" in the heartbeat of the account on the screen, at once after a switch. While its window is
    hidden no account is, and in_front() takes the first one that connects for it. So until then the file keeps the
    account from last time, which is the one Phoenix opens with."""
    if op == 40 and isinstance(d.get("qos"), dict) and d["qos"].get("active") is True:
        front = this_account()
        if front and FILE.option("front", front):
            FILE.write()
    return False
