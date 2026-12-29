# SPDX-License-Identifier: GPL-3.0-or-later
"""MusicRichPresence next to CustomRPC, both with the same application ID."""

import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
from helpers import presence

from parity_common import P, dispatch, set_setting, turn_on

import oncord
import oncord_api

N, R = "MusicRichPresence", "CustomRPC"
APP = "222333444555666777"
m = P[N]
m.ensure_thread = lambda: None
m.logins = SimpleNamespace(open_connections=lambda: [None], from_connection=m.logins.from_connection)
oncord_api.hooks["resend_presence"] = lambda: None
m.api = lambda *a, **k: (200, [])
song = {"name": "Song", "artist": "Band", "album": "", "serviceName": "Last.fm"}
playing = [song]
m.lastfm_track = lambda: playing[0]


def names(activities=()):
    p = presence(activities=[dict(a) for a in activities])
    oncord.apply_send(3, p)
    return [a["name"] for a in p["activities"]], p["activities"]


turn_on(N, R)
for key, value in {"applicationId": APP, "username": "me", "apiKey": "k", "source": "lastfm"}.items():
    set_setting(N, key, value)
P[R].SETTINGS.set("appName", "My Own")
P[R].SETTINGS.set("appID", APP)

playing[0] = None
m.tick()
assert names()[0] == ["My Own"], "no song, so nothing of ours to remove"
playing[0] = song
m.tick()
both, activities = names()
assert both == ["My Own", "Last.fm"], both
assert {a["application_id"] for a in activities} == {APP}

# Discord sends both back, and Phoenix may send them again
back = [{k: v for k, v in a.items() if k != "metadata"} for a in activities]
dispatch("SESSIONS_REPLACE", [{"session_id": "x", "activities": back}])
again = names(back)[0]
assert again.count("Last.fm") == 1 and "My Own" in again, again
playing[0] = None
m.tick()
left = names(back)[0]
assert "Last.fm" not in left and "My Own" in left, left

# "Hide with another activity" counts CustomRPC's, not our own
playing[0] = song
set_setting(N, "hideWithActivity", True)
m.tick()
dispatch("SESSIONS_REPLACE", [{"session_id": "x", "activities": [a for a in back if a["name"] == "Last.fm"]}])
turn_on(N)
for key, value in {"applicationId": APP, "username": "me", "apiKey": "k", "source": "lastfm"}.items():
    set_setting(N, key, value)
set_setting(N, "hideWithActivity", True)
m.tick()
assert names()[0] == ["Last.fm"], "hidden by itself"
dispatch("SESSIONS_REPLACE", [{"session_id": "x", "activities": back}])
assert names()[0] == [], "hidden by the other one"
print("MusicRichPresence with CustomRPC ok")
