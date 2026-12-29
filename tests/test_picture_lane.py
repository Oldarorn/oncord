# SPDX-License-Identifier: GPL-3.0-or-later
"""core/picture_lane.py between two real HTTP/2 ends (the h2 package): what Phoenix asks, gets, and what Discord sees."""

import asyncio
import logging
import random
import struct
import time
import types

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.settings
from mitmproxy import http
from mitmproxy.addons.proxyserver import Proxyserver
from mitmproxy.connection import Client, ConnectionState, Server
from mitmproxy.proxy import commands, events, layers
from mitmproxy.proxy.context import Context
from mitmproxy.test import taddons

import parity_common  # noqa: F401  (loads oncord with temp folders)

import host
import http_traffic
import picture_lane as lane

OPTIONS = taddons.context(Proxyserver()).options
HOST = "cdn.discordapp.com"
OWN = f"/avatars/{host.ONCORD_USER_ID}/{host.ONCORD_AVATAR}.webp?size=80"


clock = types.SimpleNamespace(now=1000.0)
lane.time = types.SimpleNamespace(monotonic=lambda: clock.now)  # see tick()


class Rig:
    """Phoenix <-> lane <-> Discord, without TLS and without waiting."""

    def __init__(self, error=None, alpn=b"h2", window=None, most=100):
        lane._broken = False
        client = Client(peername=("127.0.0.1", 1), sockname=("127.0.0.1", 2), state=ConnectionState.OPEN)
        client.alpn, client.sni = b"h2", HOST
        before = Context(client, OPTIONS)
        before.server.address = ("discord.com", 443)
        ours = before.fork()
        ours.server = Server(address=(HOST, 443))
        self.client, self.server = client, ours.server
        self.error, self.alpn = error, alpn
        self.lane = lane.PictureLane(ours, before)
        self.waits, self.clocks, self.closed, self.asked, self.lines = [], [], [], {}, []
        self.phoenix = h2.connection.H2Connection(h2.config.H2Configuration(header_encoding="utf-8"))
        self.discord = h2.connection.H2Connection(h2.config.H2Configuration(False, header_encoding="utf-8"))
        self.got, self.reset, self.gone, self.order, self.after = {}, {}, None, [], []
        self.feed(events.Start())
        self.phoenix.initiate_connection()
        if window is not None:
            self.phoenix.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: window})
        self.discord.local_settings[h2.settings.SettingCodes.MAX_CONCURRENT_STREAMS] = most
        self.discord.local_settings.acknowledge()
        self.discord.initiate_connection()

    def feed(self, event):
        closed = []
        for command in self.lane.handle_event(event):
            if isinstance(command, commands.OpenConnection):
                if not self.error:
                    command.connection.state, command.connection.alpn = ConnectionState.OPEN, self.alpn
                self.feed(events.OpenConnectionCompleted(command, self.error))
            elif isinstance(command, commands.SendData):
                self.lines.append((command.connection, command.data))
            elif isinstance(command, commands.CloseConnection):
                command.connection.state = ConnectionState.CLOSED
                self.closed.append(command.connection)
                closed.append(command.connection)
            elif isinstance(command, commands.StartHook):
                self.waits.append(command)
            elif isinstance(command, commands.RequestWakeup):
                self.clocks.append((clock.now + command.delay, command))
        for connection in closed:  # as mitmproxy does
            self.feed(events.ConnectionClosed(connection))

    def run(self):
        """Until nobody has anything to say."""
        while True:
            for side, end in ((self.phoenix, self.client), (self.discord, self.server)):
                if end.connected and (data := side.data_to_send()):
                    for piece in cut(data):
                        self.feed(events.DataReceived(end, piece))
            if not self.lines:
                return self
            lines, self.lines = self.lines, []
            for end, data in lines:
                if end is self.server:
                    for event in self.discord.receive_data(data):
                        self.at_discord(event)
                    continue
                for kind, flags, sid, payload in lane.Side().frames(data):
                    if self.gone is not None:  # h2 takes nothing after a goodbye
                        self.after.append((kind, sid, payload))
                        continue
                    for event in self.phoenix.receive_data(lane.frame(kind, flags, sid, payload)):
                        self.at_phoenix(event)

    def at_phoenix(self, event):
        if isinstance(event, h2.events.ResponseReceived):
            self.got[event.stream_id] = [dict(event.headers), b"", False]
        elif isinstance(event, h2.events.DataReceived):
            self.got[event.stream_id][1] += event.data
            if event.flow_controlled_length:
                self.phoenix.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
        elif isinstance(event, h2.events.StreamEnded):
            self.got[event.stream_id][2] = True
            self.order.append(event.stream_id)
        elif isinstance(event, h2.events.StreamReset):
            self.reset[event.stream_id] = event.error_code
        elif isinstance(event, h2.events.ConnectionTerminated):
            self.gone = event.error_code

    def at_discord(self, event):
        if isinstance(event, h2.events.RequestReceived):
            self.asked[event.stream_id] = dict(event.headers)

    def phoenix_asks_late(self):
        """Its request and Discord's goodbye pass each other."""
        self.phoenix.state_machine.state = h2.connection.ConnectionState.CLIENT_OPEN
        sid = self.ask("/late")
        self.run()
        return sid

    def ask(self, path, authority=HOST, method="GET", end=True, **more):
        sid = self.phoenix.get_next_available_stream_id()
        head = [(":method", method), (":scheme", "https"), (":authority", authority), (":path", path)]
        self.phoenix.send_headers(sid, head + [("accept", "image/webp"), *more.items()], end_stream=end)
        return sid

    def answer(self, sid, body, **more):
        head = [(":status", "200"), ("content-type", "image/webp"), ("alt-svc", 'h3=":443"'), ("etag", "x" * 200)]
        self.discord.send_headers(sid, head + list(more.items()))
        while body:
            size = min(len(body), 16384, self.discord.local_flow_control_window(sid))
            assert size > 0, "no room for it"
            self.discord.send_data(sid, body[:size])
            body = body[size:]
            self.run()
        self.discord.end_stream(sid)


def cut(data):
    """Bytes come in pieces of any size."""
    while data:
        n = random.choice((1, 7, 100, 5000, 100000))
        yield data[:n]
        data = data[n:]


def test_many_at_once():
    rig = Rig()
    pictures = {rig.ask(f"/avatars/{i}/a.webp?size=64"): i for i in range(90)}
    rig.run()
    assert len(rig.asked) == 90
    for sid, head in rig.asked.items():
        i = int(head[":path"].split("/")[2])
        assert head[":authority"] == HOST and head["accept"] == "image/webp"
        rig.answer(sid, bytes([i]) * (i * 700))
    rig.run()
    for sid, i in pictures.items():
        head, body, ended = rig.got[sid]
        assert ended and body == bytes([i]) * (i * 700) and head["etag"] == "x" * 200
        assert head[":status"] == "200" and "alt-svc" not in head, "Phoenix would go past the proxy"
    assert not rig.lane.streams and not rig.lane.ups and not rig.closed


def test_little_room():
    """Phoenix takes a few bytes at a time, and Discord never sends more than we can keep."""
    rig = Rig(window=1000).run()
    one, two = rig.ask("/a.png"), rig.ask("/b.png")
    rig.run()
    big = random.randbytes(300_000)
    rig.answer(1, big)
    rig.answer(3, b"")
    rig.run()
    assert rig.got[one][1:] == [big, True] and rig.got[two][1:] == [b"", True]


def test_a_big_file():
    rig = Rig().run()
    sid = rig.ask("/attachments/1/2/film.mp4")
    rig.run()
    big = bytes(30_000_000)
    rig.answer(1, big)
    assert len(rig.run().got[sid][1]) == len(big)


def test_own_and_plugins():
    """oncord's avatar and a plugin's picture, now or later. Discord doesn't hear of them."""
    asked = []

    def on_cdn(req):
        asked.append(req.path)
        if req.path == "/later":
            return http_traffic.oncord_api.later(lambda: http.Response.make(200, b"L", {"content-type": "image/png"}))
        if req.path == "/not-now":
            return http_traffic.oncord_api.later(lambda: None)
        if req.path == "/other":
            req.path = "/changed"
        return http.Response.make(200, b"N" * 40000) if req.path == "/now" else None

    async def main():
        rig = Rig()
        ids = {path: rig.ask(path) for path in (OWN, "/later", "/not-now", "/now", "/other", "/oncord/nothing")}
        rig.run()
        assert rig.got[ids[OWN]][1][:4] == b"\x89PNG" and rig.got[ids["/now"]][1:] == [b"N" * 40000, True]
        assert rig.got[ids["/oncord/nothing"]][0][":status"] == "404"
        assert [head[":path"] for head in rig.asked.values()] == ["/changed"], "the others don't wait"
        assert len(rig.waits) == 2 and ids["/later"] not in rig.got
        for wait in rig.waits:
            await asyncio.wait_for(wait.flow.wait_for_resume(), 5)
            rig.feed(events.HookCompleted(wait))
        rig.run()
        assert rig.got[ids["/later"]][1:] == [b"L", True]
        assert [head[":path"] for head in rig.asked.values()] == ["/changed", "/not-now"]

    plugin = types.SimpleNamespace(NAME="Test", on_cdn=on_cdn)
    active = http_traffic.plugin_loader.active
    http_traffic.plugin_loader.active = lambda: types.SimpleNamespace(with_hook=lambda hook: [plugin])
    try:
        asyncio.run(main())
    finally:
        http_traffic.plugin_loader.active = active
    assert len(asked) >= 4


def test_only_so_many():
    """Discord allows ten at a time: the others wait, and one that Phoenix no longer wants isn't asked for."""
    rig = Rig(most=10)
    ids = [rig.ask(f"/{i}") for i in range(30)]
    rig.run()
    assert len(rig.asked) == 10
    rig.phoenix.reset_stream(ids[12])
    rig.phoenix.reset_stream(ids[0])
    rig.run()
    for sid in range(3, 59, 2):
        rig.answer(sid, b"x")
        rig.run()
    assert "/12" not in {head[":path"] for head in rig.asked.values()} and len(rig.asked) == 29
    assert len(rig.order) == 28 and not rig.lane.streams


REFUSED = struct.pack(">I", h2.errors.ErrorCodes.REFUSED_STREAM)
FAILED = struct.pack(">I", h2.errors.ErrorCodes.INTERNAL_ERROR)


def tick(rig, seconds=lane.SILENCE):
    """The time passes, and what the lane wanted to do by then happens."""
    end = clock.now + seconds
    while due := [timer for timer in rig.clocks if timer[0] <= end]:
        first = min(due, key=lambda timer: timer[0])
        rig.clocks.remove(first)
        clock.now = first[0]
        rig.feed(events.Wakeup(first[1]))
        rig.run()
    clock.now = end
    return rig.run()


def test_discord_leaves():
    """Those it has begun with are finished. For the others Phoenix hears the goodbye first, then asks again."""
    rig = Rig()
    a, b = rig.ask("/a"), rig.ask("/b")
    rig.run()
    rig.discord.send_headers(1, [(":status", "200")])
    data = rig.discord.data_to_send() + lane.frame(lane.GOAWAY, 0, 0, struct.pack(">II", 1, 0))
    rig.feed(events.DataReceived(rig.server, data))
    rig.run()
    assert rig.gone == 0 and rig.after == [(lane.RST, b, REFUSED)] and not rig.closed
    late = rig.phoenix_asks_late()
    assert rig.after[1:] == [(lane.RST, late, REFUSED)]
    rig.discord.send_data(1, b"done", end_stream=True)
    rig.run()
    assert rig.after[2:] == [(lane.DATA, a, b"done")] and rig.closed == [rig.server], "Phoenix leaves by itself"
    assert tick(rig).closed == [rig.server, rig.client], "or not"

    rig = Rig(window=5)
    rig.phoenix.acknowledge_received_data = lambda *_: None
    a, b, c = rig.ask("/a"), rig.ask("/b"), rig.ask("/c")
    rig.run()
    rig.answer(1, b"")
    rig.discord.send_headers(3, [(":status", "200")])
    rig.discord.send_data(3, b"all of it", end_stream=True)
    rig.discord.send_headers(5, [(":status", "200")])
    rig.run()
    rig.server.state = ConnectionState.CLOSED
    rig.feed(events.ConnectionClosed(rig.server))
    rig.run()
    assert rig.got[a][2] and rig.gone == 0 and not lane._broken
    assert rig.after == [(lane.RST, c, FAILED)], "one that was begun can't be asked for again"
    rig.feed(events.DataReceived(rig.client, lane.frame(lane.WINDOW, 0, b, struct.pack(">I", 100))))
    rig.run()
    assert b"".join(x for kind, sid, x in rig.after if sid == b) == b"f it", "the rest of what was all here"


def test_dead_connection():
    """After sleep or with a new network: no answer, no error."""
    rig = Rig()
    a = rig.ask("/a")
    rig.run()
    rig.discord.receive_data = lambda data: []
    for _ in range(2):
        tick(rig)
        assert rig.gone is None
    tick(rig)
    tick(rig)
    assert rig.gone == 0 and rig.after == [(lane.RST, a, REFUSED)] and rig.server in rig.closed

    rig = Rig()
    a = rig.ask("/slow")
    rig.run()
    for _ in range(9):
        tick(rig)
    assert rig.gone is None, "it answers the pings"
    rig.answer(1, b"x")
    rig.run()
    assert rig.got[a][2]
    tick(rig)
    assert len(rig.clocks) == 1 and tick(rig, lane.IDLE - 20).gone is None, "only the goodbye is left"


def test_phoenix_closes_first():
    """Before the first answer, a few times in a row: that says nothing about Discord."""
    lane._cut, lane._answered = 0, float("-inf")
    for _ in range(4):
        rig = Rig()
        rig.ask("/a")
        rig.run()
        rig.client.state = ConnectionState.CAN_WRITE
        rig.feed(events.ConnectionClosed(rig.client))
        assert set(rig.closed) == {rig.client, rig.server} and not lane._broken


def test_phoenix_does_not_read():
    """Then mitmproxy doesn't read from Discord either, so nothing is heard of both. That isn't a dead connection."""

    def frozen():
        rig = Rig()
        a = rig.ask("/film")
        rig.run()
        rig.discord.send_headers(1, [(":status", "200")])
        rig.run()
        rig.lines, rig.run = [], lambda: rig
        return rig, a

    rig, a = frozen()
    for _ in range(9):
        tick(rig)
    assert not rig.closed
    del rig.run  # it reads again. What Discord sent arrives a bit later than Phoenix's answer to the ping
    tick(rig, lane.SILENCE - 0.1)
    rig.feed(events.DataReceived(rig.client, lane.frame(lane.PING, lane.ACK, 0, bytes(8))))
    rig.lines = [(end, data) for end, data in rig.lines if end is rig.client]
    tick(rig, 0.2)
    assert rig.gone is None and not rig.closed
    rig.discord.send_data(1, b"the end", end_stream=True)
    assert rig.run().got[a][1:] == [b"the end", True]

    rig, a = frozen()
    tick(rig, lane.FROZEN + 3 * lane.SILENCE)
    assert set(rig.closed) == {rig.client, rig.server}, "never again"
    assert not rig.clocks or tick(rig, 1000) and not rig.clocks, "nothing goes on"


def test_nobody_asks():
    """mitmproxy would close the connection without a word, and a picture asked for at that moment would be lost."""
    rig = Rig()
    a = rig.ask("/a")
    rig.run()
    rig.answer(1, b"x")
    rig.run()
    assert len(rig.clocks) <= 2, "not one for each picture"
    tick(rig, lane.IDLE - 5)
    b = rig.ask("/b")
    rig.run()
    tick(rig, lane.IDLE - 5)
    assert rig.gone is None, "a slow one isn't nobody"
    rig.answer(3, b"x")
    rig.run()
    assert rig.got[a][2] and rig.got[b][2]
    tick(rig, lane.IDLE + 1)
    assert rig.gone == 0 and rig.closed == [rig.server]
    late = rig.phoenix_asks_late()
    assert rig.after == [(lane.RST, late, REFUSED)]
    tick(rig)
    assert set(rig.closed) == {rig.client, rig.server} and not rig.clocks

    rig = Rig().run()  # one that was never used
    tick(rig, lane.IDLE + 1)
    assert rig.gone == 0 and not rig.closed
    late = rig.phoenix_asks_late()
    assert rig.after[-1] == (lane.RST, late, REFUSED) and not rig.asked
    assert tick(rig).closed == [rig.client] and not rig.clocks


def test_discord_allows_nothing():
    """Phoenix asks again on another connection instead of waiting for ever."""
    rig = Rig()
    ids = [rig.ask(f"/{i}") for i in range(3)]
    rig.run()
    rig.discord.update_settings({h2.settings.SettingCodes.MAX_CONCURRENT_STREAMS: 0})
    ids += [rig.ask(f"/more{i}") for i in range(2)]
    rig.feed(events.DataReceived(rig.server, rig.discord.data_to_send()))
    rig.run()
    for sid in (1, 3, 5):
        rig.answer(sid, b"x")
    rig.run()
    assert len(rig.order) == 3 and len(rig.asked) == 3
    tick(rig, 3 * lane.SILENCE)
    assert rig.gone == 0 and rig.after == [(lane.RST, sid, REFUSED) for sid in ids[3:]] and not lane._broken


def test_log():
    """One line shows that this way is used."""
    lines, lane._answered = [], float("-inf")
    info, lane.log.info = lane.log.info, lambda text, *more: lines.append(text)
    try:
        rig = Rig()
        ids = [rig.ask(f"/{i}") for i in range(3)]
        rig.run()
        for sid in (1, 3, 5):
            rig.answer(sid, b"x")
        assert len(rig.run().got) == len(ids) and lines == ["pictures: the fast way works"]
    finally:
        lane.log.info = info


def test_too_much():
    """Phoenix reads nothing, and Discord sends more than it may."""
    logging.disable(logging.CRITICAL)
    rig = Rig(window=0)
    rig.ask("/a")
    rig.run()
    rig.discord.send_headers(1, [(":status", "200")])
    rig.run()
    piece = lane.frame(lane.DATA, 0, 1, bytes(lane.FRAME))
    for _ in range(lane.GRANT // lane.FRAME):
        rig.feed(events.DataReceived(rig.server, piece))
    assert not lane._broken
    rig.feed(events.DataReceived(rig.server, piece))
    assert lane._broken and rig.server in rig.closed
    logging.disable(logging.NOTSET)
    lane._broken = False


def test_always_cut():
    """Something in between that ends such connections: Phoenix asks three times, so the third is mitmproxy's. But not
    when others have just worked."""

    def cut_off():
        rig = Rig()
        rig.ask("/a")
        rig.run()
        rig.server.state = ConnectionState.CLOSED
        rig.feed(events.ConnectionClosed(rig.server))

    lane._cut, lane._answered = 0, float("-inf")
    for broken in (False, True):
        cut_off()
        assert lane._broken is broken
    rig = Rig()
    rig.ask("/a")
    rig.run()
    rig.answer(1, b"x")
    rig.run()
    for _ in range(5):
        cut_off()
        assert not lane._broken
    lane._answered -= 2 * lane.SILENCE + 1
    cut_off()
    assert lane._broken
    lane._broken, lane._cut = False, 0


def test_phoenix_leaves():
    """What it waits for still comes, also what Discord wasn't asked for yet."""
    rig = Rig(most=1).run()
    rig.ask("/first")
    rig.run()
    rig.answer(1, b"")
    rig.ask("/a"), rig.ask("/b")
    rig.run()
    rig.feed(events.DataReceived(rig.client, lane.frame(lane.GOAWAY, 0, 0, bytes(8))))
    rig.answer(3, b"a")
    rig.run()
    assert not rig.closed
    rig.answer(5, b"b")
    rig.run()
    assert len(rig.order) == 3 and set(rig.closed) == {rig.client, rig.server}


def test_nonsense():
    """After it mitmproxy does the pictures."""
    logging.disable(logging.CRITICAL)
    for side in ("client", "server"):
        for data in (
            lane.frame(lane.HEADERS, lane.END_HEADERS, 1, b"\xff\xff\xff\xff\xff\xff"),
            lane.frame(lane.CONTINUATION, 0, 1, b"a"),
            struct.pack(">HBBBI", 0xFF, 0, 0, 0, 1),
            lane.frame(lane.SETTINGS, 0, 0, b"12345"),
            lane.frame(lane.HEADERS, 0, 1, b"") + lane.frame(lane.PING, 0, 0, bytes(8)),
            lane.frame(lane.HEADERS, 0, 1, b"") + lane.frame(lane.CONTINUATION, 0, 1, bytes(16000)) * 5,
        ):
            rig = Rig()
            a = rig.ask("/a")
            rig.run()
            rig.feed(events.DataReceived(getattr(rig, side), data))
            rig.run()
            assert lane._broken and rig.after == [(lane.RST, a, REFUSED)], (side, data[:20])
            tick(rig)
            assert set(rig.closed) == {rig.client, rig.server}, (side, data[:20])
    logging.disable(logging.NOTSET)
    lane._broken = False


def test_not_for_us():
    """Another host, an upload, a plugin that sends a request elsewhere: mitmproxy can, so Phoenix asks again there."""

    def on_cdn(req):
        if req.path == "/elsewhere":
            req.host = "example.com"

    plugin = types.SimpleNamespace(NAME="Test", on_cdn=on_cdn)
    active = http_traffic.plugin_loader.active
    http_traffic.plugin_loader.active = lambda: types.SimpleNamespace(with_hook=lambda hook: [plugin])
    try:
        for how in ("host", "upload", "plugin"):
            rig = Rig()
            first = rig.ask("/a")
            rig.run()
            if how == "upload":
                sid = rig.ask("/b", method="POST", end=False)
                rig.phoenix.send_data(sid, b"body", end_stream=True)
            else:
                sid = rig.ask(*(("/elsewhere",) if how == "plugin" else ("/api/v9/users/@me", "discord.com")))
            rig.run()
            assert lane._broken and rig.gone == 0 and rig.after == [(lane.RST, sid, REFUSED)], how
            assert len(rig.asked) == 1
            rig.answer(1, b"x")
            rig.run()
            rest = [(kind, sid) for kind, sid, _ in rig.after[1:]]
            assert rest[:2] == [(lane.HEADERS, first), (lane.DATA, first)], (how, "what was asked before still comes")
    finally:
        http_traffic.plugin_loader.active = active
        lane._broken = False


def test_plugins_headers():
    """HTTP/2 only knows small letters."""

    def on_cdn(req):
        req.headers["Accept-Language"] = "el"

    plugin = types.SimpleNamespace(NAME="Test", on_cdn=on_cdn)
    active = http_traffic.plugin_loader.active
    http_traffic.plugin_loader.active = lambda: types.SimpleNamespace(with_hook=lambda hook: [plugin])
    try:
        rig = Rig()
        rig.ask("/a")
        assert rig.run().asked[1]["accept-language"] == "el"
    finally:
        http_traffic.plugin_loader.active = active


def test_little_ones_first():
    """Three films that nobody reads take all the room. An avatar comes as soon as there's a bit."""
    rig = Rig().run()
    films = [rig.ask(f"/film{i}") for i in range(3)]
    rig.run()
    eat, rig.phoenix.acknowledge_received_data = rig.phoenix.acknowledge_received_data, lambda *a: None
    for up in (1, 3, 5):
        rig.answer(up, bytes(60_000))
    avatar = rig.ask("/avatar")
    rig.run()
    rig.answer(7, bytes(5000))
    rig.run()
    assert not rig.got[avatar][1] and not all(rig.got[sid][2] for sid in films)
    eat(40000, films[0])
    rig.run()
    assert rig.got[avatar][2]


def test_big_own_answer():
    """8 MB from a plugin, in a moment."""
    rig = Rig(window=1000)
    sid = rig.ask("/a")
    rig.run()
    stream = rig.lane.streams[sid]
    start = time.process_time()
    rig.lane._answer(stream, http.Response.make(200, bytes(8 << 20)))
    rig.lane.window = stream.window = 1 << 30
    rig.lane._send(stream)
    assert time.process_time() - start < 0.3 and not rig.lane.streams


def test_hints_and_trailers():
    rig = Rig()
    sid = rig.ask("/a")
    rig.run()
    rig.discord.send_headers(1, [(":status", "103"), ("link", "</b>")])
    rig.discord.send_headers(1, [(":status", "200")])
    rig.discord.send_data(1, b"abc", pad_length=200)
    rig.discord.send_headers(1, [("x-late", "1")], end_stream=True)
    rig.run()
    assert rig.got[sid] == [{":status": "200"}, b"abc", True]


def test_long_headers():
    rig = Rig()
    sid = rig.ask("/a", cookie="c" * 20000)
    rig.run()
    assert rig.asked[1]["cookie"] == "c" * 20000
    rig.answer(1, b"x", server="s" * 40000)
    assert rig.run().got[sid][0]["server"] == "s" * 40000


def test_without_http2():
    """Offline, or something in between speaks HTTP/1: mitmproxy's own layer."""
    for more in ({"error": "no route"}, {"alpn": b"http/1.1"}):
        rig = Rig(**more)
        assert not rig.lane.instead, "Phoenix hasn't asked for anything"
        rig.ask("/a")
        rig.run()
        assert isinstance(rig.lane.instead, layers.HttpLayer), more
        assert rig.closed == ([] if "error" in more else [rig.server])


def hello(name):
    """A ClientHello for `name`."""
    import ssl

    context, out = ssl.create_default_context(), ssl.MemoryBIO()
    context.set_alpn_protocols(["h2", "http/1.1"])
    tls = context.wrap_bio(ssl.MemoryBIO(), out, server_hostname=name)
    try:
        tls.do_handshake()
    except ssl.SSLWantReadError:
        return out.read()


def test_which_connections():
    def asked(context, data=b""):
        ask = types.SimpleNamespace(layer=None, context=context, data_client=lambda: data)
        lane.next_layer(ask)
        return ask.layer

    def fresh():
        context = Context(Client(peername=("a", 1), sockname=("b", 2)), OPTIONS)
        layers.modes.ReverseProxy(context)
        return context

    assert asked(fresh(), hello("discord.com")) is None and asked(fresh(), b"GET /") is None
    assert asked(fresh(), hello(HOST)[:100]) is None
    context = fresh()
    assert isinstance(asked(context, hello(HOST)).child_layer, layers.ClientTLSLayer)
    context.client.sni, context.client.alpn = HOST, b"h2"
    assert isinstance(asked(context).child_layer, lane.PictureLane)
    context = fresh()
    asked(context, hello(HOST))
    context.client.sni, context.client.alpn = HOST, b"http/1.1"
    assert isinstance(asked(context), layers.HttpLayer)
    lane._broken = True
    assert asked(fresh(), hello(HOST)) is None
    lane._broken = False
    real, lane.settings = lane.settings, lambda: {"fast_pictures": False}
    assert asked(fresh(), hello(HOST)) is None, "switched off"
    context = fresh()
    context.layers.append(layers.ClientTLSLayer(context))
    context.client.sni, context.client.alpn = HOST, b"h2"
    assert asked(context) is None, "switched off in between"
    lane.settings = real


if __name__ == "__main__":
    random.seed(3)
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("picture lane ok")
