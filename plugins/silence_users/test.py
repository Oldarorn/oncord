# SPDX-License-Identifier: GPL-3.0-or-later
"""SilenceUsers, with no network."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
from test_two_accounts import LOGIN, OTHER, A, B, both

from parity_common import ME, P, dispatch, menu, notes, sent, shows, turn_on

import menus
import oncord_guilds

NAME = "SilenceUsers"
su = P[NAME]
su.back.seconds = 3600  # the tests call now()
LOUD, CALM = "300000000000000001", "300000000000000002"
SERVER, CHANNEL, DM = "400000000000000001", "400000000000000002", "400000000000000003"
SILENT = 1 << 12
you = {"id": ME, "username": "me"}
pal = {"id": CALM, "username": "cal"}


def message(by=LOUD, **more):
    return {
        "id": "500000000000000001",
        "channel_id": CHANNEL,
        "guild_id": SERVER,
        "author": {"id": by, "username": "lou"},
        "content": f"<@{ME}> hi",
        "mentions": [],
        "mention_roles": [],
        "mention_everyone": False,
        "flags": 0,
        **more,
    }


def start(*silenced):
    sent.clear()
    notes.clear()
    su.back.waiting.clear()
    turn_on(NAME)
    for uid in silenced:
        su.silence(uid)


def updates():
    sent.clear()
    su.back.now()
    assert all(event == "MESSAGE_UPDATE" for event, _data in sent)
    return [data for _event, data in sent]


def test_a_mention():
    start(LOUD)
    was = message(mentions=[you, pal], content=f"<@{ME}> and <@{CALM}>", nonce="7")
    got = dispatch("MESSAGE_CREATE", dict(was))
    assert got == {**was, "mentions": [pal], "flags": SILENT}, "nothing else is touched"
    assert updates() == [
        {"id": was["id"], "channel_id": CHANNEL, "guild_id": SERVER, "mentions": [you, pal], "flags": 0}
    ]
    assert updates() == [], "once"


def test_everyone_and_replies():
    start(LOUD)
    got = dispatch("MESSAGE_CREATE", message(mention_everyone=True))
    assert got["mention_everyone"] is False and got["flags"] == SILENT
    assert updates()[0]["mention_everyone"] is True
    answered = {"id": "9", "channel_id": CHANNEL, "content": "q", "author": you}
    got = dispatch("MESSAGE_CREATE", message(type=19, mentions=[you], referenced_message=answered))
    assert got["mentions"] == [] and got["referenced_message"] == answered and got["type"] == 19


def test_roles():
    start(LOUD)
    oncord_guilds.me["id"] = ME
    oncord_guilds.my_roles.clear()
    got = dispatch("MESSAGE_CREATE", message(mention_roles=["61"]))
    assert got["mention_roles"] == [], "your roles aren't known, so it could be one of yours"
    assert updates()[0]["mention_roles"] == ["61"]
    oncord_guilds.my_roles[ME] = {SERVER: {"62"}}
    was = message(mention_roles=["61"])
    assert dispatch("MESSAGE_CREATE", dict(was)) == was, "a role you don't have"
    assert dispatch("MESSAGE_CREATE", message(mention_roles=["62"]))["mention_roles"] == []
    oncord_guilds.my_roles.clear()


def test_what_stays():
    start(LOUD)
    for was in (
        message(),  # no mention
        message(CALM, mentions=[you]),  # someone else
        message(mentions=[pal]),  # not you
        message(guild_id=None, channel_id=DM, mentions=[you]),  # a DM
        message(ME, mentions=[you]),
    ):
        assert dispatch("MESSAGE_CREATE", dict(was)) == was, was
    was = message(mentions=[you])
    assert dispatch("MESSAGE_UPDATE", dict(was)) == was, "an edit never pings"
    assert not su.back.waiting
    turn_on()
    assert dispatch("MESSAGE_CREATE", dict(was)) == was and not su.is_silenced(was)


def test_a_silent_one_stays_silent():
    start(LOUD)
    got = dispatch("MESSAGE_CREATE", message(mentions=[you], flags=SILENT))
    assert got["flags"] == SILENT and got["mentions"] == []
    assert "flags" not in updates()[0]


def test_changed_before_it_is_given_back():
    start(LOUD)
    dispatch("MESSAGE_CREATE", message(mentions=[you], mention_everyone=True))
    dispatch("MESSAGE_UPDATE", {"id": "500000000000000001", "channel_id": CHANNEL, "mentions": [], "flags": 4})
    back = updates()[0]
    assert "mentions" not in back and "flags" not in back and back["mention_everyone"] is True
    dispatch("MESSAGE_CREATE", message(mentions=[you]))
    dispatch("MESSAGE_DELETE", {"id": "500000000000000001", "channel_id": CHANNEL})
    assert updates() == []
    dispatch("MESSAGE_CREATE", message(mentions=[you]))
    dispatch("MESSAGE_CREATE", message(id="500000000000000002", mentions=[you]))
    gone = {"ids": ["500000000000000001", "8"], "channel_id": CHANNEL, "guild_id": SERVER}
    dispatch("MESSAGE_DELETE_BULK", gone)
    dispatch("MESSAGE_DELETE_BULK", {"ids": None})
    assert [u["id"] for u in updates()] == ["500000000000000002"]
    dispatch("MESSAGE_CREATE", message(mentions=[you]))
    dispatch("MESSAGE_UPDATE", {"id": "500000000000000001", "channel_id": CHANNEL, "mentions": [], "flags": 0})
    assert updates() == [], "nothing is left to bring back"
    dispatch("MESSAGE_CREATE", message(mentions=[you]))
    sent.clear()
    su.on_switch(False)
    assert sent[0][1]["mentions"] == [you], "switched off: at once"


def test_odd_messages():
    start(LOUD)
    for odd in (None, [], {}, {"author": None}, {"author": {}}, {"author": {"id": LOUD}}, message(id=None)):
        dispatch("MESSAGE_CREATE", odd)
    for gone in ("mentions", "mention_roles", "mention_everyone", "flags"):
        for was in (message(mentions=[you]), message(mentions=[you])):
            was.pop(gone)
            dispatch("MESSAGE_CREATE", was)
        dispatch("MESSAGE_CREATE", message(**{"mentions": [None, you], gone: None}))
    su.back.waiting.clear()
    was = message(mentions=[you])
    del was["guild_id"]  # the shared view knows the server
    oncord_guilds.on_dispatch("CHANNEL_CREATE", {"id": CHANNEL, "type": 0, "guild_id": SERVER})
    assert dispatch("MESSAGE_CREATE", was)["mentions"] == []
    for saved in (None, [], "x", {"1": None}):
        su.save(saved)
        su.people()
        su.SETTINGS.items()


def test_other_plugins_get_the_real_one():
    start(LOUD)
    turn_on(NAME, "MessageLogger", "AutoDndWhilePlaying", "XSOverlay")
    su.silence(LOUD)
    xs = P["XSOverlay"]
    loud, calm = message(mentions=[you]), message(CALM, mentions=[you])
    assert xs.should_notify(calm) and not xs.should_notify(loud)
    dispatch("MESSAGE_CREATE", loud)
    kept = P["MessageLogger"].cache[loud["id"]]
    assert kept["mentions"] == [you] and kept["flags"] == 0


def test_choosing():
    start()
    assert shows("user", NAME, "silence", LOUD) and not shows("user", NAME, "unsilence", LOUD)
    dispatch("MESSAGE_CREATE", message())
    told = menu("user", NAME, "silence", LOUD, SERVER)
    assert told == f"{LOUD}'s mentions in servers won't ping this PC any more.", told
    assert not shows("user", NAME, "silence", LOUD) and shows("user", NAME, "unsilence", LOUD)
    assert not shows("user", NAME, "silence", ME) and not shows("user", NAME, "unsilence", ME)
    assert su.silence(ME).startswith("That's you") and list(su.people()) == [LOUD]
    key, row, _value = su.SETTINGS.items()[-1]
    assert key == f"person:{LOUD}" and row["description"] == f"User ID {LOUD}"
    su.SETTINGS.set(key, "unsilence")
    assert not su.people() and shows("user", NAME, "silence", LOUD)
    su.SETTINGS.set("add", f"<@{LOUD}>, {CALM}")
    assert list(su.people()) == [LOUD, CALM]
    assert menu("user", NAME, "unsilence", CALM) == f"{CALM}'s mentions ping you again."
    try:
        su.SETTINGS.set("add", "lou")
        raise AssertionError("that's no id")
    except ValueError:
        assert notes[-1] == "Write the person's user ID, a number of 17 to 20 digits."


def test_menus_after_a_start():
    start()
    su.save({LOUD: "lou"})
    for begin in (lambda: dispatch("READY", {"user": you}), lambda: su.on_switch(True)):
        menus._answers.clear()
        su._menus["told"] = False
        begin()
        lines = menus.menu_when_lines()
        assert (NAME, "unsilence", "user", LOUD) in lines and (NAME, "silence", "user", LOUD) in lines, lines


def test_two_accounts():
    a, b = both()
    turn_on(NAME)
    su.back.waiting.clear()
    su.silence(OTHER)
    to_a = message(OTHER, mentions=[{"id": A, "username": "a"}])
    assert a.event("MESSAGE_CREATE", dict(to_a))["mentions"] == []
    assert b.event("MESSAGE_CREATE", dict(to_a)) == to_a, "it doesn't ping the other account"
    everyone = message(OTHER, id="500000000000000002", mention_everyone=True)
    for discord in (a, b):
        assert discord.event("MESSAGE_CREATE", dict(everyone))["mention_everyone"] is False
    assert len(su.back.waiting) == 2
    su.back.waiting.clear()
    su.save({A: "a"})
    from_a = message(A, mentions=[{"id": B, "username": "b"}])
    assert b.event("MESSAGE_CREATE", dict(from_a)) == from_a, "never one of your own"


def test_ordinary_messages_stay_as_they_are():
    start(LOUD)
    turn_on(NAME, "KeywordNotify")
    was = message(content="dinner?")
    assert dispatch("MESSAGE_CREATE", dict(was)) == was and not su.back.waiting


def test_the_connection_breaks():
    """What was silenced just before gets its mentions back once that connection is there again."""
    a, b = both()
    turn_on(NAME)
    su.back.waiting.clear()
    su.silence(OTHER)
    everyone = message(OTHER, mention_everyone=True)

    def breaks(discord, again):
        assert discord.event("MESSAGE_CREATE", dict(everyone))["mention_everyone"] is False
        discord.ends()
        updates()
        assert su.back.waiting, "it still waits"
        discord.connect()
        again()
        assert su.back._timer, "a moment after the messages that were missed"
        assert [u["mention_everyone"] for u in updates()] == [True] and not su.back.waiting

    def resumes(discord):
        discord.sends(6, {"token": LOGIN[discord.uid], "session_id": discord.session})
        discord.event("RESUMED", {"_trace": []})

    breaks(a, lambda: resumes(a))
    breaks(a, a.signs_in)
    b.event("MESSAGE_CREATE", dict(everyone))
    b.ends()
    assert updates() == [] and su.back.waiting, "the other account's connection is no help"
    b.connect()
    a.event("RESUMED", {})
    assert updates() == [] and su.back.waiting
    resumes(b)
    assert len(updates()) == 1
    for discord in (a, b):
        discord.event("MESSAGE_CREATE", dict(everyone))
    a.ends()
    assert len(updates()) == 1 and su.back.waiting, "b has it, a doesn't yet"
    a.connect()
    resumes(a)
    a.event("MESSAGE_DELETE", {"id": everyone["id"], "channel_id": CHANNEL})
    assert updates() == [], "deleted meanwhile"
    a.event("MESSAGE_CREATE", dict(everyone))
    a.ends()
    su.on_switch(False)
    assert not su.back.waiting, "off, it doesn't hear of a new connection"
    b.ends()


if __name__ == "__main__":
    test_a_mention()
    test_everyone_and_replies()
    test_roles()
    test_what_stays()
    test_a_silent_one_stays_silent()
    test_changed_before_it_is_given_back()
    test_odd_messages()
    test_other_plugins_get_the_real_one()
    test_choosing()
    test_menus_after_a_start()
    test_two_accounts()
    test_ordinary_messages_stay_as_they_are()
    test_the_connection_breaks()
    print("SilenceUsers ok")
