# SPDX-License-Identifier: GPL-3.0-or-later
"""Streaks, with no network."""

import datetime
import json
import os
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
from mitmproxy.test import tflow, tutils
from test_two_accounts import OTHER, A, B, both

from parity_common import ME, P, answer, dispatch, set_setting, turn_on

import oncord
import oncord_guilds
from discord_data import EPOCH_MS
from pictures import image_type

NAME = "Streaks"
st = P[NAME]
PAL, BOT = "300000000000000001", "300000000000000009"
DM = "400000000000000001"
BOTH = st.YOU | st.THEY
NOW = datetime.date(2026, 12, 29).toordinal()
clock = {"day": NOW}
st.today = lambda: clock["day"]


def at(day, hour=12, minute=0):
    """A message id of that day (0: today, -1: yesterday) in this PC's time zone."""
    date = datetime.datetime.combine(datetime.date.fromordinal(NOW + day), datetime.time(hour, minute))
    return str((int(date.timestamp() * 1000) - EPOCH_MS) << 22)


def message(by, day=0, hour=12, minute=0, **more):
    return {
        "id": at(day, hour, minute),
        "channel_id": DM,
        "channel_type": 1,
        "type": 0,
        "content": "a secret",
        "author": {"id": by, "username": "someone"},
        **more,
    }


def start(**settings):
    clock["day"] = NOW
    st.streaks.clear()
    st.dms.clear()
    st.FILE = pathlib.Path(tempfile.mkdtemp()) / "streaks.json"
    turn_on(NAME)
    for key, value in settings.items():
        set_setting(NAME, key, value)
    dispatch("READY", {"user": {"id": ME}, "private_channels": [{"id": DM, "type": 1, "recipient_ids": [PAL]}]})


def wrote(*days, who=(ME, PAL)):
    for day in days:
        for author in who:
            dispatch("MESSAGE_CREATE", message(author, day))


def badge(uid=PAL, **data):
    got = answer(f"/api/v9/users/{uid}/profile?with_mutual_guilds=true", {"user": {"id": uid}, **data})
    return next((b for b in got.get("badges") or [] if b["id"] == st.BADGE), None)


def test_days_in_a_row():
    start()
    wrote(-2, -1, 0)
    assert badge() == {"id": "oncord_streak", "description": "DM streak: 3 days", "icon": "streak_oncord_3"}
    clock["day"] += 1
    assert badge()["description"] == "DM streak: 3 days, you both need to write today"
    wrote(1, who=(PAL,))
    assert badge()["description"] == "DM streak: 3 days, you need to write today"
    wrote(1, who=(ME,))
    assert badge()["description"] == "DM streak: 4 days"
    clock["day"] += 2
    assert badge() is None, "a whole day without both"
    wrote(3)
    assert badge() is None and st.streak(ME, PAL) == (1, BOTH), "it starts again at 1"


def test_who_is_missing_today():
    start()
    wrote(-2, -1)
    assert badge()["description"] == "DM streak: 2 days, you both need to write today"
    wrote(0, who=(ME,))
    assert badge()["description"] == "DM streak: 2 days, they need to write today"
    wrote(0, who=(PAL,))
    assert badge()["description"] == "DM streak: 3 days"


def test_midnight():
    start(smallest=1)
    dispatch("MESSAGE_CREATE", message(ME, -1, 23, 59))
    dispatch("MESSAGE_CREATE", message(PAL, 0, 0, 0))
    assert badge() is None
    dispatch("MESSAGE_CREATE", message(PAL, -1, 0, 0))
    assert st.streak(ME, PAL) == (1, st.THEY)
    assert badge()["description"] == "DM streak: 1 day, you need to write today"


def test_time_zones():
    if not hasattr(time, "tzset"):
        return
    kept = os.environ.get("TZ")
    try:
        noon = str((int(datetime.datetime(2026, 12, 29, 12, tzinfo=datetime.UTC).timestamp() * 1000) - EPOCH_MS) << 22)
        for zone, day in (("UTC", NOW), ("Etc/GMT-14", NOW + 1), ("Etc/GMT+12", NOW)):
            os.environ["TZ"] = zone
            time.tzset()
            assert st.day_of(noon) == day, zone
    finally:
        os.environ.pop("TZ") if kept is None else os.environ.update(TZ=kept)
        time.tzset()


def test_what_discord_loads():
    """Messages of days on which this PC was off, the newest first, a page at a time."""
    start()
    wrote(-5)
    assert badge() is None
    page = [message(who, day) for day in (0, -1, -2) for who in (ME, PAL)] + [message(ME, -3)]
    answer(f"/api/v9/channels/{DM}/messages?limit=50", page)
    assert badge()["icon"] == "streak_oncord_3"
    answer(f"/api/v9/channels/{DM}/messages?limit=50", [message(PAL, -3), message(ME, -4), message(PAL, -4)])
    assert badge()["icon"] == "streak_oncord_6", "the hole is filled"
    before = json.dumps(st.streaks)
    answer(f"/api/v9/channels/{DM}/messages?limit=50", page)
    assert json.dumps(st.streaks) == before, "nothing counts twice"


def test_only_real_messages_in_dms():
    start(smallest=1)
    for wrong in (
        message(PAL, type=3),  # a call
        message(PAL, type=6),  # a pin
        message(PAL, author={"id": PAL, "username": "x", "bot": True}),
        message(PAL, webhook_id="5"),
        message(PAL, channel_id="77", channel_type=3),  # a group
        message(PAL, channel_id="78", channel_type=0, guild_id="5"),
        message("300000000000000005"),  # nobody of this DM
        message(PAL, 5),  # in the future
    ):
        dispatch("MESSAGE_CREATE", message(ME, channel_id=wrong["channel_id"], channel_type=wrong["channel_type"]))
        dispatch("MESSAGE_CREATE", wrong)
        assert badge() is None, wrong
    dispatch("MESSAGE_CREATE", message(PAL, type=19))  # a reply
    assert badge()


def test_the_file():
    start()
    wrote(*range(0, -401, -1))  # as you scroll up
    wrote(-3, who=(BOT,))
    text = st.FILE.read_text(encoding="utf-8")
    assert json.loads(text) == {ME: {PAL: {"both": [[NOW - 400, NOW]], "one": {}}}}, text
    st.streaks.clear()
    st.load()
    assert badge()["icon"] == "streak_oncord_401"
    clock["day"] += st.KEEP + 1
    dispatch("MESSAGE_CREATE", message(ME, st.KEEP + 1))
    assert st.streaks[ME][PAL] == {"both": [], "one": {clock["day"]: st.YOU}}, "old days are forgotten"
    for broken in ("", "[]", "{", '{"1": 2}', '{"1": {"2": {}}}', '{"1": {"2": {"both": [[1]], "one": {}}}}'):
        st.streaks.clear()
        st.FILE.write_text(broken, encoding="utf-8")
        st.load()
        assert not st.streaks, broken


def test_a_wrong_clock():
    """Only the days of messages decide what is old."""
    start()
    wrote(-2, -1, 0)
    clock["day"] = NOW + 400
    dispatch("MESSAGE_CREATE", message(ME, 1))
    assert st.streaks[ME][PAL]["both"] == [[NOW - 2, NOW]]
    st.streaks.clear()
    st.load()
    clock["day"] = NOW + 1
    assert st.streak(ME, PAL) == (3, st.YOU)


def test_what_is_kept_of_the_file():
    start()
    good, late = {"both": [[NOW - 3, NOW]], "one": {}}, {"both": [], "one": {str(NOW - 100): 1}}
    bad = {"1": {"both": [[1]], "one": {}}, "2": None, "3": {"both": 5, "one": {}}, "4": {"both": [], "one": {"x": 1}}}
    far = {"both": [[NOW + 900, NOW + 900]], "one": {}}  # rules nobody else out
    st.FILE.write_text(json.dumps({ME: {**bad, "5": late, "6": far, PAL: good}, OTHER: {PAL: late}, "7": []}))
    st.load()
    assert st.streaks[ME].keys() == {PAL, "6"} and st.streak(ME, PAL) == (4, BOTH), st.streaks
    assert st.streaks[OTHER] == {PAL: {"both": [], "one": {NOW - 100: 1}}}, "each account by its own newest day"


def test_written_only_when_it_changed():
    start()
    writes, write = [], st._write
    st._write = lambda: writes.append(1)
    try:
        wrote(-1, 0)
        assert len(writes) == 4
        wrote(-1, 0, -90, -91)
        answer(f"/api/v9/channels/{DM}/messages?limit=50", [message(ME, -90), message(PAL, -90)])
        assert len(writes) == 4 and st.streaks[ME].keys() == {PAL}
    finally:
        st._write = write


def test_profiles():
    start(smallest=3)
    wrote(-1, 0)
    assert badge() is None
    set_setting(NAME, "smallest", 2)
    real = {"id": "x", "description": "HypeSquad", "icon": "abc"}
    got = answer(f"/api/v9/users/{PAL}/profile", {"user": {"id": PAL}, "badges": [real]})
    assert got["badges"][1] == real and len(got["badges"]) == 2
    ours = [{"id": f"o{n}", "description": "Developer", "icon": f"oncord_{n}"} for n in range(2)]
    many = [{"id": f"b{n}", "description": "A badge", "icon": f"{n:032x}"} for n in range(9)]
    for first, rest in ((ours, many), ([], many), (ours, []), ([], [None, "x", {}, *many]), ([], [many[0], *ours])):
        got = answer(f"/api/v9/users/{PAL}/profile", {"user": {"id": PAL}, "badges": [*first, *rest]})["badges"]
        assert [b["id"] for b in got[: len(first) + 1]] == [*(b["id"] for b in first), st.BADGE]
        assert got[: len(first)] == first and got[len(first) + 1 :] == rest
    assert badge(badges=None) and badge(ME) is None and badge(OTHER) is None
    turn_on()
    assert badge() is None


def test_odd_data():
    start()
    for odd in (None, [], {}, {"author": None}, {"author": {}}, message(PAL, id=None), message(PAL, id="x")):
        dispatch("MESSAGE_CREATE", odd)
    dispatch("MESSAGE_CREATE", message(PAL, id="9" * 40))
    for channels in (None, [None], [{}], [{"id": "5", "type": 1}], [{"id": "5", "type": 1, "recipients": [None]}]):
        dispatch("READY", {"user": {"id": ME}, "private_channels": channels})
    dispatch("READY_SUPPLEMENTAL", {"lazy_private_channels": [{"id": "6", "type": 1, "recipient_ids": [PAL]}]})
    assert st.dms[ME, "6"] == PAL
    answer(f"/api/v9/channels/{DM}/messages", {"message": "no"})
    answer(f"/api/v9/channels/{DM}/messages", [None, {}, {"id": "5", "channel_id": DM}])
    answer(f"/api/v9/users/{PAL}/profile", [])
    assert not st.streaks.get(ME)


def test_switched_on_later():
    """READY went by, so the shared view says whose DM it is."""
    start(smallest=1)
    st.dms.clear()
    oncord_guilds.on_dispatch("CHANNEL_CREATE", {"id": DM, "type": 1, "recipients": [{"id": PAL, "username": "pal"}]})
    wrote(0)
    assert badge()


def test_two_accounts():
    a, b = both()
    start(smallest=1)
    st.dms.clear()
    st.streaks.clear()
    a.ready(
        private_channels=[
            {"id": "71", "type": 1, "recipient_ids": [OTHER]},
            {"id": "73", "type": 1, "recipient_ids": [B]},
        ]
    )
    b.ready(
        private_channels=[
            {"id": "72", "type": 1, "recipient_ids": [OTHER]},
            {"id": "73", "type": 1, "recipient_ids": [A]},
        ]
    )
    for author in (A, OTHER):
        a.event("MESSAGE_CREATE", message(author, channel_id="71"))
    b.event("MESSAGE_CREATE", message(OTHER, channel_id="72"))
    assert st.streak(A, OTHER) == (1, BOTH) and st.streak(B, OTHER) == (0, 0)
    for author in (A, B):  # the two write to each other, and both connections get it
        for discord in (a, b):
            discord.event("MESSAGE_CREATE", message(author, channel_id="73"))
    assert st.streak(A, B) == st.streak(B, A) == (1, BOTH)

    def profile(discord):
        f = discord.asks(f"/users/{OTHER}/profile")
        f.response = tutils.tresp(status_code=200, content=json.dumps({"user": {"id": OTHER}}).encode())
        f.response.headers["content-type"] = "application/json"
        oncord.response(f)
        return json.loads(f.response.content).get("badges")

    assert profile(a) and not profile(b), "each its own"


def test_picture():
    turn_on(NAME)

    def cdn(path):
        f = tflow.tflow()
        f.request = tutils.treq(method=b"GET", path=path.encode(), host="cdn.discordapp.com", port=443)
        f.request.headers["host"] = "cdn.discordapp.com"
        oncord.request(f)
        return f.response

    for days in (1, 12, 365, 12345):
        got = cdn(f"/badge-icons/streak_oncord_{days}.png?size=64")
        assert got.status_code == 200 and image_type(got.content) == "image/png"
    assert cdn("/badge-icons/8a88d63823d8a71cd5e390baa45efa02.png") is None
    draw, st.draw = st.draw, lambda days: 1 / 0
    try:
        assert cdn("/badge-icons/streak_oncord_77.png").status_code == 404, "Discord never hears of it"
    finally:
        st.draw = draw
    turn_on()
    assert cdn("/badge-icons/streak_oncord_12.png").status_code == 404


if __name__ == "__main__":
    test_days_in_a_row()
    test_who_is_missing_today()
    test_midnight()
    test_time_zones()
    test_what_discord_loads()
    test_only_real_messages_in_dms()
    test_the_file()
    test_a_wrong_clock()
    test_what_is_kept_of_the_file()
    test_written_only_when_it_changed()
    test_profiles()
    test_odd_data()
    test_switched_on_later()
    test_two_accounts()
    test_picture()
    print("Streaks ok")
