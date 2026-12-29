# SPDX-License-Identifier: GPL-3.0-or-later
"""core/music_apps.py: what each system says about its players. No real player."""

import base64
import json
import socket
import struct
import threading
from unittest.mock import patch

import parity_common  # noqa: F401  (loads oncord with temp folders)

import music_apps as m

logged = []
m.log = type("Log", (), {"info": staticmethod(lambda text, *args: logged.append(text % args))})


def player(**changes):
    p = {
        "id": "spotify",
        "name": "",
        "playing": True,
        "title": "Song",
        "artist": "Band",
        "album": "LP",
        "position": 30_000,
        "duration": 200_000,
        "updated": None,
        "cover": "https://i.scdn.co/image/abc",
        "url": "https://open.spotify.com/track/1",
    }
    return dict(p, **changes)


def test_which_app():
    names = {
        "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify": "Spotify",
        "Spotify.exe": "Spotify",
        "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App": "Apple Music",
        "com.apple.Music": "Apple Music",
        "com.squirrel.TIDAL.TIDAL": "TIDAL",
        "foobar2000.exe": "foobar2000",
        "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic": "Media Player",
        "vlc.instance7389": "VLC",
        "Some_New.Player.exe": "Some New Player",
    }
    for app, name in names.items():
        assert m.name_app(player(id=app, url=""))["name"] == name, app
    assert m.known_app("compdf.exe") is None, "mpd is a word of its own"
    browsers = {
        "librewolf.instance_1_22": "LibreWolf",
        "zen.exe": "Zen Browser",
        "app.zen_browser.zen": "Zen Browser",
        "floorp.exe": "Floorp",
        "waterfox": "Waterfox",
        "company.thebrowser.Arc": "Arc",
        "com.apple.Safari": "Safari",
    }
    for app, name in browsers.items():
        assert m.OTHER_APPS.get(m.known_app(app)) == name, app
    for app in ("Frozen.exe", "zenith.exe", "search.exe", "Monarch"):
        assert m.known_app(app) not in ("zen", "arc"), app
    assert m.name_app(player(id="308046B0AF4A39CB", url=""))["name"] == "Firefox"
    assert m.name_app(player(id="music.youtube.com-1A2B_x!App", url=""))["name"] == "YouTube Music"


def test_what_apps_get_wrong():
    for texts in ({"title": "Advertisement"}, {"title": " "}, {"title": "Spotify", "artist": "", "name": "Spotify"}):
        assert m.tidy(player(**texts)) is None, texts
    p = m.tidy(m.name_app(player(id="AppleMusicWin", artist="Band — Song - Single", album="", url="")))
    assert (p["artist"], p["album"]) == ("Band", "Song")
    assert m.tidy(player(artist="Band - Topic"))["artist"] == "Band"


# Linux


def packed(order, kind, value, at):
    """value as D-Bus bytes that start at offset `at`: enough types for a player."""
    size = {"s": 4, "o": 4, "u": 4, "x": 8, "g": 1, "v": 1, "a": 4, "(": 8, "{": 8}[kind[0]]
    out = b"\0" * (-at % size)
    if kind in "so":
        return out + struct.pack(order + "I", len(value.encode())) + value.encode() + b"\0"
    if kind == "g":
        return out + bytes([len(value)]) + value.encode() + b"\0"
    if kind in "ux":
        return out + struct.pack(order + {"u": "I", "x": "q"}[kind], value)
    if kind == "v":
        out += packed(order, "g", value[0], 0)
        return out + packed(order, value[0], value[1], at + len(out))
    if kind[0] == "a":
        inner = kind[1:]
        items = list(value.items()) if inner[0] == "{" else value
        first = at + len(out) + 4
        pad = b"\0" * (-first % (8 if inner[0] in "({x" else 4 if inner[0] in "sou" else 1))
        body = b""
        for item in items:
            body += packed(order, inner, item, first + len(pad) + len(body))
        return out + struct.pack(order + "I", len(body)) + pad + body
    rest = kind[1:-1]
    for part in value:
        one, rest = m.Values.split(rest)
        out += packed(order, one, part, at + len(out))
    return out


def message(order, kind, serial, signature="", value=None):
    body = packed(order, signature, value, 0) if signature else b""
    fields = [(5, ("u", serial))] + ([(8, ("g", signature))] if signature else [])
    head = b""
    for code, variant in fields:
        head += b"\0" * (-len(head) % 8) + bytes([code]) + packed(order, "v", variant, len(head) % 8 + 1)
    start = (b"l" if order == "<" else b"B") + bytes([kind, 0, 1]) + struct.pack(order + "III", len(body), 9, len(head))
    return start + head + b"\0" * (-len(head) % 8) + body


SONG = {
    "mpris:trackid": ("o", "/org/player/1"),
    "xesam:title": ("s", "Déjà Vu"),
    "xesam:artist": ("as", ["Ann", "Bob"]),
    "mpris:length": ("x", 200_000_000),
}
PROPS = {"PlaybackStatus": ("s", "Playing"), "Position": ("x", 5_000_000), "Metadata": ("a{sv}", SONG)}


class FakeBus(m.Bus):
    """A bus at the other end of a socket pair, which answers in the given byte order."""

    def __init__(self, order, answers=None):
        self.sock, there = socket.socketpair()
        self.sock.settimeout(5)
        self.serial = 0
        answers = answers or [
            message(order, 2, 1, "as", [m.MPRIS + "player", m.MPRIS + "playerctld", "org.other"]),
            message(order, 4, 0) + message(order, 2, 2, "a{sv}", PROPS),  # a signal comes in between
            message(order, 3, 3, "s", "no Identity"),
        ]

        def serve():
            with there:
                for answer in answers:
                    there.recv(4096)
                    there.sendall(answer)

        threading.Thread(target=serve, daemon=True).start()


def test_mpris():
    for order in "<>":
        reader = m.Linux.__new__(m.Linux)
        reader.bus, reader.names = FakeBus(order), {}
        (p,) = reader.read()
        reader.close()
        assert (p["id"], p["title"], p["artist"], p["playing"]) == ("player", "Déjà Vu", "Ann, Bob", True), p
        assert (p["position"], p["duration"], p["cover"]) == (5000, 200_000, "")
    ad = {"PlaybackStatus": "Playing", "Metadata": {"mpris:trackid": "spotify:ad:1", "xesam:title": "Buy"}}
    assert m.from_mpris("spotify", "", ad) is None
    assert m.from_mpris("x", "", {"PlaybackStatus": "Stopped", "Metadata": {}}) is None
    assert m.from_mpris("x", "", {"PlaybackStatus": "Playing"}) is None


def test_broken_player():
    nothing = m.Values(struct.pack("<I", 8) + b"\0" * 12, "<")
    reading = threading.Thread(target=lambda: raised.append(fails(lambda: nothing.read("a()"))), daemon=True)
    raised = []
    reading.start()
    reading.join(5)
    assert raised == [True], "it never ended"

    # an answer that can't be read is that player's fault, and the others still count
    bad = message("<", 2, 2, "aau", [[1, 2]]).replace(b"\x03aau", b"\x03a()")
    bus = FakeBus("<", [bad, message("<", 2, 3, "as", ["next"])])
    bus.serial = 1
    assert not bus.ask("a.b", "/a", "a.b", "GetAll") and bus.ask("a.b", "/a", "a.b", "GetAll") == [["next"]]


def test_strange_values():
    song = {"PlaybackStatus": "Playing", "Metadata": {"xesam:title": "A", "mpris:length": float("inf")}}
    p = m.from_mpris("x", "X", {**song, "Position": float("nan")})
    assert p["position"] is None and p["duration"] is None and p["title"] == "A"
    long = m.tidy({**p, "title": "a " * 100_000})
    assert len(long["title"]) <= m.LONGEST


def fails(call):
    try:
        call()
    except ValueError:
        return True
    return False


# Windows and macOS


def test_windows_lines():
    said = {"id": "a.exe", "playing": True, "title": "宇多田", "artist": "", "album": ""}
    rows = [dict(said, position=12_500, duration=200_000, updated=5), dict(said, position=0, duration=0, updated=-9)]
    first, second = m.from_windows(base64.b64encode(json.dumps(rows).encode()))
    assert first["title"] == "宇多田" and (first["position"], first["updated"]) == (12_500, 5)
    assert (second["position"], second["duration"], second["updated"]) == (None, None, None)
    assert m.from_windows(base64.b64encode(b"[]")) == []
    media_player = dict(rows[0], id="Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic")
    for kind, shown in (("Music", 1), ("Video", 0), ("", 0)):
        line = base64.b64encode(json.dumps([dict(media_player, kind=kind)]).encode())
        assert len(m.from_windows(line)) == shown, "Media Player also plays your videos"
    logged.clear()
    assert m.from_windows(base64.b64encode(b'[{"error":"COMException in line 40"}]')) == []
    assert "COMException in line 40" in logged[-1]
    assert '"' not in m.WINDOWS_SCRIPT, "it is an argument on a command line"


def test_mac_lines():
    row = {"id": "com.spotify.client", "playing": True, "title": "S", "artist": "B", "album": "", "position": 1}
    (p,) = m.from_mac(json.dumps([dict(row, duration=9, cover="", track="spotify:track:abc")]))
    assert p["url"] == "https://open.spotify.com/track/abc" and "track" not in p
    (p,) = m.from_mac(json.dumps([dict(row, duration=0, cover="", track="spotify:local:my:file")]))
    assert p["url"] == "" and p["duration"] is None and m.from_mac("") == []
    logged.clear()
    assert m.from_mac('[{"error": "-1743"}]') == [] and "-1743" in logged[-1]


def test_mac_fails():
    reader, run = m.Mac.__new__(m.Mac), m.subprocess.run
    m.subprocess.run = lambda *a, **k: m.subprocess.CompletedProcess(a, 1, stdout="", stderr="Secret Song: error")
    try:
        reader.read()
    except ConnectionError as e:
        assert "1" in str(e) and "Secret" not in str(e)
    else:
        raise AssertionError("a failure read as: nothing plays")
    finally:
        m.subprocess.run = run


def test_windows_program():
    """Only Windows' own PowerShell, never one from the current folder."""
    started = []

    def popen(cmd, **_more):
        started.append(cmd[0])
        raise FileNotFoundError(cmd[0])

    with (
        patch.object(m.subprocess, "Popen", popen),
        patch("shutil.which", lambda name: "C:/here/powershell.exe"),
        patch.dict(m.os.environ, SystemRoot="C:/nowhere"),
    ):
        try:
            m.Windows()
        except (OSError, AttributeError) as e:
            assert not isinstance(e, AttributeError), e
    assert len(started) == 1 and started[0].startswith("C:/nowhere"), started


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
    print("music apps ok")
