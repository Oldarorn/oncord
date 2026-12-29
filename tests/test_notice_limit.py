# SPDX-License-Identifier: GPL-3.0-or-later
"""However much other people write, a plugin's notices stay few (core/notices.py)."""

from helpers import wait_until

from parity_common import P, dispatch, set_setting, turn_on

import discord_api
import notices
import oncord_api

shown = []
notices.show_notice = lambda title, body="", **_: shown.append(body) or True
oncord_api.hooks.update(notify=notices.notify, notice=getattr(notices, "notice", None))


def test_a_flood_becomes_one_notice():
    notices.WHILE = 0.3
    turn_on("KeywordNotify")
    set_setting("KeywordNotify", "words", "cheese")
    for n in range(100):
        author = {"id": str(1000 + n), "username": f"user{n}"}
        dispatch("MESSAGE_CREATE", {"id": str(n), "channel_id": "9", "author": author, "content": "cheese"})
    assert len(shown) == notices.MOST, len(shown)
    wait_until(lambda: len(shown) > notices.MOST)
    assert shown[-1].startswith("95 more notices like this. The latest: user99 wrote cheese"), shown[-1]


def test_your_own_clicks_are_answered():
    shown.clear()
    turn_on("SendTimestamps")
    plugin = P["SendTimestamps"]
    exec("def answer(text): notify(text)", vars(plugin).setdefault("made", {"notify": oncord_api.notify}))
    vars(plugin)["made"].update(__name__=plugin.__name__, NAME=plugin.NAME)
    answer = vars(plugin)["made"]["answer"]
    with discord_api.user_context():
        for n in range(20):
            answer(f"done {n}")
    assert len(shown) == 20
    for _ in range(3 * notices.MOST):
        notices.notify("oncord's own")
    assert len(shown) == 20 + 3 * notices.MOST, "core's aren't counted"
    shown.clear()
    for n in range(notices.MOST + 1):
        answer(f"by itself {n}")
    assert len(shown) == notices.MOST
    wait_until(lambda: len(shown) > notices.MOST)


def test_strange_times_are_left_as_they_are():
    for number in ("9" * 320, "9" * 5000, "-" + "9" * 400):
        for how in ("R", "f"):
            text = f"<t:{number}:{how}>"
            assert notices.plain(text) == text
    assert notices.plain("<t:0:R>").endswith(" ago")


if __name__ == "__main__":
    test_a_flood_becomes_one_notice()
    test_your_own_clicks_are_answered()
    test_strange_times_are_left_as_they_are()
    print("notice limit ok")
