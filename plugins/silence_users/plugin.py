# SPDX-License-Identifier: GPL-3.0-or-later
# The idea is from Equicord's SilenceUsers by dka,
# GPL-3.0-or-later, Copyright (c) 2026 Vendicated and contributors.
"""Keeps the mentions, replies and @everyone of chosen people from pinging you in servers. Phoenix pings and counts when
a message arrives, so that copy doesn't mention you, and a moment later an update brings back what Discord sent. Their
other messages notify you as before, as in a server set to all messages. The counts that Discord sends when you connect
don't say who mentioned you, so those stay. Your phone pings too."""

import re
import threading

import oncord_guilds
from give_back import GiveBack
from oncord_api import (
    SUPPRESS_NOTIFICATIONS,
    config,
    define_settings,
    hooks,
    is_mine,
    known_user,
    menu_update,
    notify,
    save_config,
    this_account,
    user_menu,
    who,
)

NAME = "SilenceUsers"
DESCRIPTION = "Stops mentions by people you choose from pinging you in servers on this PC"
CATEGORY = "Chat"
SETUP = "right-click a person and pick Silence under oncord"
RESTART_NEEDED = False
RUN_LAST = True  # the other plugins get the message as Discord sent it
EVENTS = ("MESSAGE_CREATE", *GiveBack.EVENTS)

USER_ID = re.compile(r"(?<!\d)\d{17,20}(?!\d)")
lock = threading.RLock()
_menus = {"told": False}  # the settings can't be read yet when this file is loaded
back = GiveBack()


def people():
    """{id: the name they had when they were added}"""
    saved = config(NAME).get("people")
    return {str(uid): str(name or "") for uid, name in saved.items()} if isinstance(saved, dict) else {}


def save(table):
    save_config(NAME, {**config(NAME), "people": table})


def name_of(uid):
    user = known_user(uid)
    return who(user) if user else people().get(uid) or uid


def silence(uid, _gid=None):
    uid = str(uid)
    if is_mine(uid):
        return "That's you. You can only silence other people."
    name = name_of(uid)
    with lock:
        save({**people(), uid: "" if name == uid else name})
    menu_update("user", uid)
    return f"{name}'s mentions in servers won't ping this PC any more."


def unsilence(uid, _gid=None):
    uid = str(uid)
    name = name_of(uid)
    with lock:
        save({other: name for other, name in people().items() if other != uid})
    menu_update("user", uid)
    return f"{name}'s mentions ping you again."


def add(text):
    ids = USER_ID.findall(text)
    if not ids:
        notify("Write the person's user ID, a number of 17 to 20 digits.")
        raise ValueError("a user ID")
    for uid in dict.fromkeys(ids):
        notify(silence(uid))


def listed():
    return {
        f"person:{uid}": {
            "type": "button",
            "label": name_of(uid),
            "description": f"User ID {uid}",
            "options": [("unsilence", "Unsilence")],
            "on_click": lambda _value, uid=uid: unsilence(uid),
        }
        for uid in people()
    }


SETTINGS = define_settings(
    NAME,
    {
        "add": {
            "type": "add",
            "label": "Silence someone",
            "description": "Their user ID, if you can't right-click them in Discord",
            "set": add,
        },
    },
    more=listed,
)


def server_of(msg):
    """None in a DM."""
    return msg.get("guild_id") or (oncord_guilds.channel(msg.get("channel_id")) or {}).get("guild_id")


def is_me(user):
    me, uid = this_account(), user.get("id") if isinstance(user, dict) else None
    return is_mine(uid) if me is None else str(uid) == me


def pings_you(msg, server):
    if msg.get("mention_everyone") or any(map(is_me, msg.get("mentions") or [])):
        return True
    roles = {str(r) for r in msg.get("mention_roles") or []}
    yours = oncord_guilds.own_roles(server)
    return bool(roles) and (yours is None or not roles.isdisjoint(yours))


def is_silenced(msg):
    """Also for XSOverlay, which works out by itself what pings you."""
    if not hooks["plugin_enabled"](NAME):
        return False
    uid = str((msg.get("author") or {}).get("id"))
    if uid not in people() or is_mine(uid):
        return False
    server = server_of(msg)
    return bool(server) and pings_you(msg, server)


def quiet(msg):
    """{field: what Phoenix gets at first} for those that ping or count."""
    first = {}
    if msg.get("mentions"):
        first["mentions"] = [u for u in msg["mentions"] if not is_me(u)]
    if msg.get("mention_everyone"):
        first["mention_everyone"] = False
    if msg.get("mention_roles"):
        first["mention_roles"] = []
    # in a server that notifies you of every message. One that is silent already stays that way
    if not (msg.get("flags") or 0) & SUPPRESS_NOTIFICATIONS:
        first["flags"] = (msg.get("flags") or 0) | SUPPRESS_NOTIFICATIONS
    return first


def on_message(msg):
    if not msg.get("id") or not msg.get("channel_id") or not is_silenced(msg):
        return False
    first = quiet(msg)
    back.later(msg, {field: msg.get(field) or 0 if field == "flags" else msg[field] for field in first})
    msg.update(first)
    return True


def on_dispatch(event, data):
    if event not in EVENTS or not isinstance(data, dict):
        return False
    if not _menus["told"]:
        tell_menus()
    if event == "MESSAGE_CREATE":
        return on_message(data)
    back.news(event, data)
    return False


def tell_menus():
    _menus["told"] = True
    menu_update("user", *people())


def on_switch(on):
    if on:
        tell_menus()
    else:
        back.stop()


user_menu(
    NAME,
    "silence",
    "Silence",
    silence,
    icon="BellSlash",
    when=lambda uid: not is_mine(uid) and uid not in people(),
    shown_unknown=True,
)
user_menu(NAME, "unsilence", "Unsilence", unsilence, icon="Bell", when=lambda uid: uid in people())
