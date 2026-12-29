# SPDX-License-Identifier: GPL-3.0-or-later
"""The short way for Discord's pictures. mitmproxy needs about a millisecond of Python for each, so a list full of
avatars or emojis filled slower than in Phoenix alone. Here one HTTP/2 connection from Phoenix becomes one to Discord,
and frames are passed on. A request still goes through http_traffic.request, so plugins see and answer the same ones.

It is only used once Discord's file server has answered in HTTP/2. Otherwise (offline, a virus scanner in between), and
after any error here or a request it isn't made for (until the next start), mitmproxy does it all as before. So it does with
"fast_pictures": false in settings.json.

Phoenix asks again by itself, at most twice, for a picture that is "refused", if it wasn't begun. Before that it has to
hear a goodbye, or it asks on the same connection."""

import heapq
import struct
import sys
import time
from collections import deque
from dataclasses import dataclass

from hpack import Decoder
from mitmproxy import hooks, http
from mitmproxy.connection import ConnectionState, Server
from mitmproxy.net.tls import starts_like_tls_record
from mitmproxy.proxy import commands, events, layer, layers, tunnel
from mitmproxy.proxy.layers.http import HTTPMode
from mitmproxy.proxy.layers.tls import parse_client_hello

from http_traffic import CDN_HOST
from logs import log
from settings_store import settings

PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
DATA, HEADERS, RST, SETTINGS, PUSH, PING, GOAWAY, WINDOW, CONTINUATION = 0, 1, 3, 4, 5, 6, 7, 8, 9
END_STREAM, ACK, END_HEADERS, PADDED, PRIORITY = 1, 1, 4, 8, 0x20
MAX_STREAMS, FIRST_WINDOW = 3, 4  # settings
FAILED, REFUSED = 2, 7  # 7: "not processed", Phoenix asks again
FRAME = 16384  # the biggest one everybody takes
MOST = 2**31 - 1
AT_ONCE = 100  # requests
GRANT = 1 << 23  # bytes of one picture on their way to us, and what's given back in one go
MOST_HEADERS = 1 << 16
SILENCE = 10  # seconds. After two of them, the second with a ping, the connection is dead (sleep, another network)
FROZEN = 300  # seconds in which neither answers a ping. Then all is closed
IDLE = 300  # seconds without a picture until the goodbye. After 600 mitmproxy closes a connection without one
GOODBYE = 5  # seconds that Phoenix has to leave by itself


def frame(kind, flags, sid, payload=b""):
    return struct.pack(">HBBBI", len(payload) >> 8, len(payload) & 255, kind, flags, sid) + payload


OUR_SETTINGS = frame(SETTINGS, 0, 0, struct.pack(">HI", MAX_STREAMS, AT_ONCE))

_broken = False
_cut = 0  # connections in a row that ended before any answer
_answered = float("-inf")  # when Discord last answered


def next_layer(nextlayer):
    """mitmproxy's hook: which protocol does a connection speak? Asked at its first bytes, and for one to Discord's
    pictures again when it is decrypted."""
    if nextlayer.layer or _broken or settings().get("fast_pictures") is False:
        return
    context = nextlayer.context
    last = context.layers[-1]
    if isinstance(last, layers.modes.ReverseProxy) and _for_pictures(nextlayer.data_client()):
        stack = tunnel.LayerStack()
        stack /= layers.ServerTLSLayer(context)
        stack /= layers.ClientTLSLayer(context)
    elif isinstance(last, layers.ClientTLSLayer) and context.client.sni == CDN_HOST:
        if context.client.alpn != b"h2":
            nextlayer.layer = _mitmproxys(context)
            return
        ours = context.fork()
        ours.server = Server(address=(CDN_HOST, 443), transport_protocol="tcp")
        ours.server.sni = CDN_HOST
        stack = tunnel.LayerStack()
        stack /= layers.ServerTLSLayer(ours)
        stack /= PictureLane(ours, context)
    else:
        return
    nextlayer.layer = stack[0]


def _for_pictures(data):
    if not starts_like_tls_record(data):
        return False
    try:
        hello = parse_client_hello(data)
    except ValueError:
        return False
    return bool(hello) and hello.sni == CDN_HOST


def _mitmproxys(context):
    return layers.HttpLayer(context, HTTPMode.transparent)


hooks.all_hooks.pop("oncord_picture_wait", None)  # an older version of this module's


@dataclass
class OncordPictureWaitHook(commands.StartHook):
    """Ends when the flow is resumed. No addon has a function for it."""

    flow: http.HTTPFlow


class Stream:
    """One request of Phoenix's."""

    __slots__ = ("id", "window", "waiting", "begun", "ended", "up", "request", "given", "room", "sent")

    def __init__(self, sid, window):
        self.id, self.window = sid, window
        self.waiting = deque()  # what Phoenix has no room for yet
        self.begun = False  # Phoenix has the first part of the answer
        self.ended = False  # nothing comes after `waiting`
        self.up = None  # its number at Discord's, until all of it is here
        self.request = None
        self.given = self.sent = 0  # bytes: room for more that Discord isn't told of yet, and to Phoenix
        self.room = GRANT  # bytes that Discord may still send


class Broken(Exception):
    """One side doesn't keep to HTTP/2."""


def _text(value):
    n = len(value)
    if n < 127:
        return bytes((n,)) + value
    head, n = bytearray((127,)), n - 127
    while n >= 128:
        head.append(n & 127 | 128)
        n >>= 7
    head.append(n)
    return bytes(head) + value


def header_frames(sid, fields, end, first=False):
    """Spelled out, without the table both sides would have to keep: so some answers can be ours. The first to a side
    says that the table is empty, or one that wants a small table would wait for that."""
    block = b"\x20" * first + b"".join([b"\0" + _text(name) + _text(value) for name, value in fields])
    pieces = [block[i : i + FRAME] for i in range(0, len(block), FRAME)] or [b""]
    out = []
    for i, piece in enumerate(pieces):
        flags = END_HEADERS if i == len(pieces) - 1 else 0
        out.append(frame(CONTINUATION, flags, sid, piece) if i else frame(HEADERS, flags | end, sid, piece))
    return b"".join(out)


class Side:
    """What arrives from one of the two, in frames."""

    def __init__(self):
        self.buffer = bytearray()
        self.decoder = Decoder()
        self.told = False  # had headers from us
        self.block = None  # headers that go on in the next frame: stream, flags, bytes

    def frames(self, data):
        buffer = self.buffer
        buffer += data
        at, end = 0, len(buffer)
        try:
            while end - at >= 9:
                high, low, kind, flags, sid = struct.unpack_from(">HBBBI", buffer, at)
                size = high << 8 | low
                if size > FRAME:
                    raise Broken(f"a frame of {size} bytes")
                if end - at < 9 + size:
                    break
                payload = bytes(buffer[at + 9 : at + 9 + size])
                at += 9 + size
                yield kind, flags, sid & MOST, payload
        finally:
            del buffer[:at]

    def headers(self, kind, flags, sid, payload):
        """(stream, fields, whether it ends there), or None until all of them are there."""
        if kind == HEADERS:
            if self.block:
                raise Broken("headers in headers")
            payload = unpadded(flags, payload)
            self.block = [sid, flags, payload[5:] if flags & PRIORITY else payload]
        elif not self.block or self.block[0] != sid:
            raise Broken("a continuation of nothing")
        else:
            self.block[2] += payload
        if len(self.block[2]) > MOST_HEADERS:
            raise Broken("too many headers")
        if not flags & END_HEADERS:
            return None
        sid, first, block = self.block
        self.block = None
        return sid, self.decoder.decode(block, raw=True), first & END_STREAM


def unpadded(flags, payload):
    if not flags & PADDED:
        return payload
    if not payload or payload[0] >= len(payload):
        raise Broken("padding longer than the frame")
    return payload[1 : len(payload) - payload[0]]


def settings_in(payload):
    if len(payload) % 6:
        raise Broken("settings of a wrong size")
    return dict(struct.iter_unpack(">HI", payload))


def asks(data):
    """Is there a request behind the preface? Also True for what isn't HTTP/2."""
    if data[: len(PREFACE)] != PREFACE[: len(data)]:
        return True
    at = len(PREFACE)
    while len(data) >= at + 9:
        if data[at + 3] == HEADERS:
            return True
        at += 9 + int.from_bytes(data[at : at + 3])
    return False


def number(payload):
    if len(payload) != 4:
        raise Broken("a number of a wrong size")
    return struct.unpack(">I", payload)[0] & MOST


class PictureLane(layer.Layer):
    def __init__(self, context, before):
        super().__init__(context)
        self.before = before  # the context without this lane
        self.instead = None  # mitmproxy's own HTTP layer
        self.held, self.begun = [], b""  # until Phoenix asks for something
        self.phoenix, self.discord = Side(), Side()
        self.streams, self.ups = {}, {}  # Phoenix's number -> Stream, Discord's -> Stream
        self.queue = deque()  # streams that Discord has no room for yet
        self.last, self.next_up = 0, 1
        self.most = 10  # until Discord says how many it takes
        self.settled = False
        self.window, self.first_window = 65535, 65535  # Phoenix's room
        self.unreturned = 0
        self.answers = False  # has Discord answered anything?
        self.heard, self.ticking = True, False
        self.silent = 0  # seconds since we pinged both
        self.phoenix_read = None  # when it answered that ping
        self.stuck = False  # Discord let us ask for nothing at the last look
        self.over = False
        self.timers = {}  # Wakeup's command -> what to do then
        self.idle_since, self.idle_timer = time.monotonic(), False
        self.left = False  # Discord is gone
        self.closing = False  # Phoenix was told to use a new connection
        self.saying_goodbye = False
        self.phoenix_leaves = False
        self.to_phoenix, self.to_discord = [], []

    def _handle_event(self, event):
        if isinstance(event, events.Wakeup) and event.command in self.timers:
            then = self.timers.pop(event.command)
            if not self.instead:
                yield from self._pass_on(event, then)
        elif self.instead:
            if not (isinstance(event, events.ConnectionEvent) and event.connection is self.context.server):
                yield from self.instead.handle_event(event)
        elif self.held is not None:
            yield from self._begin(event)
        else:
            yield from self._pass_on(event)

    def _after(self, seconds, then):
        timer = commands.RequestWakeup(seconds)
        self.timers[timer] = then
        return timer

    def _begin(self, event):
        """At first Phoenix opens a connection for every picture and then uses one: Discord only hears of that one."""
        self.held.append(event)
        if isinstance(event, events.Start):
            self.idle_timer = True
            yield self._after(IDLE, self._idle)
        if isinstance(event, events.ConnectionClosed):
            yield commands.CloseConnection(self.context.client)
            return
        if isinstance(event, events.DataReceived):
            self.begun += event.data
        if not asks(self.begun):
            return
        server = self.context.server
        error = "no HTTP/2 from Phoenix"
        if self.begun.startswith(PREFACE):
            error = yield commands.OpenConnection(server)
        if error or server.alpn != b"h2":
            if not error:
                yield commands.CloseConnection(server)
            self.instead = _mitmproxys(self.before)
            for held in self.held:
                yield from self.instead.handle_event(held)
            self.held = None
            return
        self.held = None
        ours = struct.pack(">HIHI", 2, 0, FIRST_WINDOW, GRANT)  # 2: no pictures it wasn't asked for
        room = frame(WINDOW, 0, 0, struct.pack(">I", MOST - 65535))
        yield commands.SendData(server, PREFACE + frame(SETTINGS, 0, 0, ours) + room)
        yield commands.SendData(self.context.client, OUR_SETTINGS)
        begun, self.begun = self.begun[len(PREFACE) :], b""
        yield from self._pass_on(events.DataReceived(self.context.client, begun))

    def _pass_on(self, event, then=None):
        global _broken
        if self.over:
            return
        client, server = self.context.client, self.context.server
        try:
            if isinstance(event, events.DataReceived):
                if event.connection is client:
                    yield from self._from_phoenix(event.data)
                elif not self.left:
                    self._from_discord(event.data)
            elif isinstance(event, events.HookCompleted):
                self._decided(event.command.flow)
            elif then:
                then()
            elif isinstance(event, events.ConnectionClosed):
                if event.connection is client:
                    self.over = True
                else:
                    self._discord_left()
        except Exception as error:
            if isinstance(error, Broken):
                log.warning("pictures: %s. mitmproxy passes them on until the next start", error)
            else:
                log.exception("pictures: mitmproxy passes them on until the next start")
            _broken = True
            self.over = isinstance(event, events.DataReceived) and event.connection is client
            self._discord_left()
        for connection, out in ((client, self.to_phoenix), (server, self.to_discord)):
            if out and connection.state & ConnectionState.CAN_WRITE:
                yield commands.SendData(connection, b"".join(out))
            out.clear()
        self.over = self.over or (self.phoenix_leaves and not self.streams)
        if self.closing and not self.streams and not self.saying_goodbye and not self.over:
            self.saying_goodbye = True
            yield self._after(GOODBYE, self._leave)
        if (self.ups or self.queue) and not self.ticking and not self.over:
            self.ticking = True
            yield self._after(SILENCE, self._tick)
        if self.streams:
            self.idle_since = None
        elif not self.idle_since:
            self.idle_since = time.monotonic()
        if self.idle_since and not self.idle_timer and not self.closing and not self.over:
            self.idle_timer = True
            yield self._after(max(1, self.idle_since + IDLE - time.monotonic()), self._idle)
        if (self.over or self.left or self.saying_goodbye) and server.state & ConnectionState.CAN_WRITE:
            yield commands.CloseConnection(server)
        if self.over and client.state & ConnectionState.CAN_WRITE:
            yield commands.CloseConnection(client)

    def _leave(self):
        self.over = True

    def _idle(self):
        self.idle_timer = False
        if not self.idle_since or time.monotonic() - self.idle_since < IDLE - 1:
            return
        if self.held is not None:  # Phoenix never asked for anything here
            self.held, self.left = None, True
            if not self.begun.startswith(PREFACE):
                self._leave()
                return
            self.phoenix.buffer += self.begun[len(PREFACE) :]
            self.to_phoenix.append(OUR_SETTINGS)
        self._stop(MOST)

    def _tick(self):
        """Without this, a picture on a dead connection waits for many minutes."""
        self.ticking = False
        stuck, self.stuck = self.stuck, bool(self.queue) and not self.ups
        if stuck and self.stuck:
            log.info("pictures: Discord takes no requests here, so Phoenix asks on a new connection")
            self._discord_left()
        elif not self.ups or self.heard:
            self.heard, self.silent = False, 0
        elif not self.silent:
            self.silent, self.phoenix_read = SILENCE, None
            for out in (self.to_discord, self.to_phoenix):
                out.append(frame(PING, 0, 0, bytes(8)))
        elif self.phoenix_read is None and self.silent < FROZEN:
            self.silent += SILENCE  # while Phoenix doesn't read, mitmproxy doesn't read from Discord either
        elif self.phoenix_read is None:
            log.info("pictures: neither Phoenix nor Discord says anything any more")
            self._leave()
            self._discord_left()
        elif time.monotonic() - self.phoenix_read >= SILENCE / 2:  # else Discord's part may only be on its way
            log.info("pictures: nothing comes from Discord any more, so Phoenix asks on a new connection")
            self._discord_left()

    # Phoenix

    def _from_phoenix(self, data):
        for kind, flags, sid, payload in self.phoenix.frames(data):
            if self.phoenix.block and kind != CONTINUATION:
                raise Broken("something between headers")
            if kind in (HEADERS, CONTINUATION):
                got = self.phoenix.headers(kind, flags, sid, payload)
                if got:
                    yield from self._asked(*got)
            elif kind == WINDOW:
                self._more_room(sid, number(payload))
            elif kind == SETTINGS:
                if not flags & ACK:
                    self._phoenix_settings(settings_in(payload))
            elif kind == RST:
                stream = self.streams.get(sid)
                if stream:
                    if stream.up:
                        self.to_discord.append(frame(RST, 0, stream.up, payload))
                    self._done(stream)
            elif kind == PING:
                if flags & ACK:
                    self.phoenix_read = time.monotonic()
                else:
                    self.to_phoenix.append(frame(PING, ACK, 0, payload))
            elif kind == GOAWAY:
                self.phoenix_leaves = True

    def _phoenix_settings(self, wants):
        self.to_phoenix.append(frame(SETTINGS, ACK, 0))
        first = wants.get(FIRST_WINDOW)
        if first is not None:
            for stream in self.streams.values():
                stream.window += first - self.first_window
            self.first_window = first
            self._send_waiting()

    def _more_room(self, sid, more):
        if sid == 0:
            self.window += more
            self._send_waiting()
        elif sid in self.streams:
            stream = self.streams[sid]
            stream.window += more
            self._send(stream)

    def _asked(self, sid, fields, end):
        if sid <= self.last:
            return  # what may follow a body
        self.last = sid
        if self.closing:
            self._reset(sid, REFUSED)
            return
        stream = self.streams[sid] = Stream(sid, self.first_window)
        first = {name: value for name, value in fields if name.startswith(b":")}
        rest = [(name, value) for name, value in fields if not name.startswith(b":")]
        authority = first.get(b":authority", b"")
        if not end or authority.split(b":")[0].lower() != CDN_HOST.encode():
            self._not_for_us(stream)
            return
        flow = http.HTTPFlow(self.context.client, self.context.server)
        flow.request = http.Request(
            host=CDN_HOST,
            port=443,
            method=first.get(b":method", b"GET"),
            scheme=b"https",
            authority=authority,
            path=first.get(b":path", b"/"),
            http_version=b"HTTP/2.0",
            headers=http.Headers(rest),
            content=b"",
            trailers=None,
            timestamp_start=0,
            timestamp_end=0,
        )
        stream.request = flow
        try:
            sys.modules["http_traffic"].request(flow)  # the newest, if oncord was updated
        except Exception:
            log.exception("pictures: a request went wrong")
            self._not_for_us(stream)
            return
        if flow.intercepted:
            wait = OncordPictureWaitHook(flow)
            wait.blocking = self  # true, but only this picture waits
            yield wait
        else:
            self._decided(flow)

    def _decided(self, flow):
        stream = next((s for s in reversed(self.streams.values()) if s.request is flow), None)
        if not stream:
            return  # Phoenix no longer wants it
        req = flow.request
        if flow.response:
            self._answer(stream, flow.response)
        elif (req.host, req.port, req.scheme) != (CDN_HOST, 443, "https") or req.raw_content:  # a plugin's doing
            self._not_for_us(stream)
        elif self.closing:
            self._refuse(stream)
        else:
            self.queue.append(stream)
            self._ask_discord()

    def _not_for_us(self, stream):
        """An upload, or to another host: mitmproxy can do it, on a new connection."""
        global _broken
        if not _broken:
            _broken = True
            log.info("pictures: a request of another kind. mitmproxy passes them on until the next start")
        self._stop(MOST)
        self._refuse(stream)

    def _answer(self, stream, response):
        body = response.raw_content or b""
        fields = [(b":status", b"%d" % response.status_code)]
        fields += [(k.lower(), v) for k, v in response.headers.fields if k.lower() not in (b"connection", b"alt-svc")]
        self._begin_answer(stream, fields, 0 if body else END_STREAM)
        stream.ended = True
        if body:
            stream.waiting.extend(body[i : i + FRAME] for i in range(0, len(body), FRAME))
            self._send(stream)
        else:
            self._done(stream)

    def _begin_answer(self, stream, fields, end):
        stream.begun = True
        self.to_phoenix.append(header_frames(stream.id, fields, end, not self.phoenix.told))
        self.phoenix.told = True

    def _give(self, stream, data, end):
        if data or not stream.waiting:
            stream.waiting.append(data)
        if end:
            self._all_here(stream)
        self._send(stream)

    def _all_here(self, stream):
        stream.ended = True
        self.ups.pop(stream.up, None)
        stream.up = None
        self._ask_discord()

    def _send(self, stream):
        while self._send_one(stream):
            pass

    def _send_one(self, stream):
        """One frame, if there is one and room for it."""
        waiting = stream.waiting
        if waiting:
            data = waiting[0]
            size = max(0, min(len(data), FRAME, self.window, stream.window))
            if data and not size:
                return False
            if size == len(data):
                waiting.popleft()
            else:
                waiting[0] = data[size:]
                data = data[:size]
            self.window -= size
            stream.window -= size
            stream.sent += size
            last = stream.ended and not waiting
            self.to_phoenix.append(frame(DATA, END_STREAM if last else 0, stream.id, data))
            if stream.up:
                self._give_back(stream, size)
            if last:
                self._done(stream)
        return bool(waiting)

    def _send_waiting(self):
        """Those that got the least go first, so that a film doesn't hold up the avatars."""
        line = [(s.sent, s.id, s) for s in self.streams.values() if s.waiting]
        heapq.heapify(line)
        while line and self.window > 0:
            stream = line[0][2]
            if self._send_one(stream):
                heapq.heapreplace(line, (stream.sent, stream.id, stream))
            else:
                heapq.heappop(line)

    def _reset(self, sid, why):
        self.to_phoenix.append(frame(RST, 0, sid, struct.pack(">I", why)))

    def _refuse(self, stream):
        self._reset(stream.id, FAILED if stream.begun else REFUSED)
        self._done(stream)

    def _done(self, stream):
        self.streams.pop(stream.id, None)
        if stream.up and self.ups.pop(stream.up, None):
            self._ask_discord()
        elif stream in self.queue:
            self.queue.remove(stream)

    # Discord

    def _ask_discord(self):
        while self.queue and len(self.ups) < self.most and not self.closing:
            stream = self.queue.popleft()
            stream.up, self.next_up = self.next_up, self.next_up + 2
            self.ups[stream.up] = stream
            req = stream.request.request
            stream.request = None
            fields = [
                (b":method", req.data.method),
                (b":scheme", b"https"),
                (b":authority", req.data.authority),
                (b":path", req.data.path),
                *((name.lower(), value) for name, value in req.headers.fields),
            ]
            self.to_discord.append(header_frames(stream.up, fields, END_STREAM, not self.discord.told))
            self.discord.told = True

    def _from_discord(self, data):
        self.heard = True
        for kind, flags, sid, payload in self.discord.frames(data):
            if self.discord.block and kind != CONTINUATION:
                raise Broken("something between headers")
            stream = self.ups.get(sid)
            if kind == DATA:
                self.unreturned += len(payload)
                if self.unreturned >= GRANT:
                    self.to_discord.append(frame(WINDOW, 0, 0, struct.pack(">I", self.unreturned)))
                    self.unreturned = 0
                if stream:
                    stream.room -= len(payload)
                    if stream.room < 0:
                        raise Broken("more of a picture than there is room for")
                    data = unpadded(flags, payload)
                    stream.given += len(payload) - len(data)
                    self._give(stream, data, bool(flags & END_STREAM))
            elif kind in (HEADERS, CONTINUATION):
                got = self.discord.headers(kind, flags, sid, payload)
                if got and stream:
                    # with alt-svc Phoenix could switch to HTTP/3, which goes past the proxy
                    fields = [field for field in got[1] if field[0] != b"alt-svc"]
                    self._pass_headers(stream, fields, got[2])
            elif kind == RST:
                if stream:
                    self.to_phoenix.append(frame(RST, 0, stream.id, payload))
                    self._done(stream)
            elif kind == SETTINGS:
                if not flags & ACK:
                    self.most = settings_in(payload).get(MAX_STREAMS, self.most if self.settled else AT_ONCE)
                    self.settled = True
                    self.to_discord.append(frame(SETTINGS, ACK, 0))
                    self._ask_discord()
            elif kind == PING:
                if not flags & ACK:
                    self.to_discord.append(frame(PING, ACK, 0, payload))
            elif kind == GOAWAY:
                self._stop(number(payload[:4]))
            elif kind == PUSH:
                raise Broken("a picture nobody asked for")

    def _pass_headers(self, stream, fields, end):
        global _cut, _answered
        if not end and not stream.begun and fields[0][1].startswith(b"1"):
            return  # hints, before the answer
        if _answered < 0:
            log.info("pictures: the fast way works")
        self.answers, _cut, _answered = True, 0, time.monotonic()
        if stream.waiting:  # trailers, and Phoenix has no room for what comes before: it can do without them
            self._all_here(stream)
            return
        self._begin_answer(stream, fields, end)
        if end:
            self._done(stream)

    def _give_back(self, stream, size):
        stream.given += size
        if stream.given >= GRANT // 2:
            self.to_discord.append(frame(WINDOW, 0, stream.up, struct.pack(">I", stream.given)))
            stream.room += stream.given
            stream.given = 0

    def _stop(self, last):
        """Discord answers up to `last` and then leaves. Phoenix asks for the others again, on a new connection."""
        if not self.closing:
            self.closing = True
            self.to_phoenix.append(frame(GOAWAY, 0, 0, struct.pack(">II", self.last, 0)))
        for stream in [*self.queue, *(s for up, s in self.ups.items() if up > last)]:
            self._refuse(stream)

    def _discord_left(self):
        """What is all here, or comes from a plugin, Phoenix still gets."""
        global _broken, _cut
        if self.ups and not self.answers and not self.over:
            _cut += 1
            # not if others just worked: a busy moment, and mitmproxy loses more pictures when a connection ends
            if _cut >= 2 and not _broken and time.monotonic() - _answered > 2 * SILENCE:
                _broken = True
                log.warning("pictures: the connection is always cut. mitmproxy passes them on until the next start")
        self.left = True
        self._stop(-1)
