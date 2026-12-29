# SPDX-License-Identifier: GPL-3.0-or-later
"""People you blocked or ignored: nothing of theirs is shown or told by a plugin (core/blocked_people.py)."""

from parity_common import ME, P, dispatch, notes, set_setting, turn_on

import blocked_people
import logins

GUILD, CHANNEL = "111111111111111111", "222222222222222222"


def said(uid, text, mid="333333333333333333", **more):
    author = {"id": uid, "username": "user" + uid}
    return dict({"id": mid, "channel_id": CHANNEL, "author": author, "content": text, "embeds": []}, **more)


def ready():
    relationships = [{"id": "66", "type": 2}, {"id": "77", "type": 0, "user_ignored": True}, {"id": "88", "type": 1}]
    dispatch(
        "READY",
        {
            "user": {"id": ME},
            "guilds": [{"id": GUILD, "name": "Base", "channels": [{"id": CHANNEL, "name": "general", "type": 0}]}],
            "relationships": relationships,
        },
    )


def test_keywords():
    turn_on("KeywordNotify", "NoBlockedMessages")
    set_setting("KeywordNotify", "words", "cheese")
    ready()
    notes.clear()
    for uid in ("66", "77"):
        dispatch("MESSAGE_CREATE", said(uid, "cheese"))
    assert not notes, notes
    dispatch("MESSAGE_CREATE", said("88", "cheese"))
    assert len(notes) == 1


def test_link_previews():
    turn_on("MessageLinkEmbeds")
    ready()
    for uid, shown in (("66", 0), ("77", 0), ("88", 1)):
        mid = "4444444444444444" + uid
        dispatch("MESSAGE_CREATE", said(uid, "their words", mid))
        link = said("5", f"https://discord.com/channels/{GUILD}/{CHANNEL}/{mid}", "5" + mid[1:])
        dispatch("MESSAGE_CREATE", link)
        assert len(link["embeds"]) == shown, (uid, link["embeds"])


def test_overlay():
    turn_on("XSOverlay")
    ready()
    ping = [{"id": ME, "username": "me"}]
    for uid, wanted in (("66", False), ("77", False), ("88", True)):
        msg = said(uid, "hi", guild_id=GUILD, mentions=ping)
        assert P["XSOverlay"].should_notify(msg) is wanted, uid


def test_each_account_has_its_own():
    kept, now = logins.whose, {"who": "1"}
    logins.whose = lambda: now["who"]
    blocked_people.lists.clear()
    try:
        blocked_people.on_dispatch("READY", {"relationships": [{"id": "66", "type": 2}]})
        now["who"] = "2"
        blocked_people.on_dispatch("READY", {"relationships": []})
        assert not blocked_people.wrote(said("66", "x"))
        now["who"] = "1"
        assert blocked_people.wrote(said("66", "x"))
        now["who"] = None
        assert blocked_people.wrote(said("66", "x")), "not known which account: better not shown"
        for odd in ([], {"relationships": 3}, {"relationships": [None, {"user": 1}]}):
            blocked_people.on_dispatch("READY", odd)
    finally:
        logins.whose = kept
        blocked_people.lists.clear()


if __name__ == "__main__":
    test_keywords()
    test_link_previews()
    test_overlay()
    test_each_account_has_its_own()
    print("blocked people ok")
