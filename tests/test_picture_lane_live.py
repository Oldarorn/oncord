# SPDX-License-Identifier: GPL-3.0-or-later
"""core/picture_lane.py in the real mitmproxy, with TLS and sockets: Phoenix's side and a pretend Discord are both here."""

import asyncio
import contextlib
import logging
import socket
import ssl
import tempfile
import time
import types
from pathlib import Path

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions
import h2.settings
from cryptography.hazmat.primitives import serialization
from mitmproxy import certs, http
from mitmproxy.addons import next_layer, proxyserver, tlsconfig
from mitmproxy.master import Master
from mitmproxy.options import Options

import parity_common  # noqa: F401  (loads oncord with temp folders)

import http_traffic
import oncord
import picture_lane as lane

HOST = "cdn.discordapp.com"
FOLDER = Path(tempfile.mkdtemp(prefix="oncord-test-"))
PATIENCE = 30  # seconds
REFUSED = h2.errors.ErrorCodes.REFUSED_STREAM


def pem(store, name):
    """A certificate for `name`, with its key, in one file."""
    entry = store.get_cert(name, [certs.x509.DNSName(name)])
    key = entry.privatekey.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    file = FOLDER / f"{name}.pem"
    file.write_bytes(key + entry.cert.to_pem())
    return file


class Discord:
    """A file server. The path says what comes back: /size/what. `quirk(server, connection, stream, path)` may do it
    instead (True)."""

    def __init__(self, quirk=None, settings=None, alpn=("h2",), name=HOST):
        self.quirk, self.settings, self.alpn, self.name = quirk, settings or {}, alpn, name
        self.connections, self.asked = [], []

    async def start(self, store):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(pem(store, self.name))
        context.set_alpn_protocols(list(self.alpn))
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=context)
        self.port = self.server.sockets[0].getsockname()[1]

    async def serve(self, reader, writer):
        if writer.get_extra_info("ssl_object").selected_alpn_protocol() != "h2":
            return await self.old_http(reader, writer)
        end = End(reader, writer, False, self.settings)
        self.connections.append(end)
        end.on_request = lambda sid, head: self.answer(end, sid, head)
        await end.run()

    async def old_http(self, reader, writer):
        with contextlib.suppress(OSError, asyncio.IncompleteReadError):
            while True:
                line = (await reader.readuntil(b"\r\n\r\n")).split(b" ")[1].decode()
                self.asked.append(line)
                size = int(line.split("/")[1])
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: %d\r\n\r\n" % size + bytes(size))

    def answer(self, end, sid, head):
        path = head[":path"]
        self.asked.append(path)
        if self.quirk and self.quirk(self, end, sid, path):
            return
        size = int(path.split("/")[1])
        end.h2.send_headers(sid, [(":status", "200"), ("content-length", str(size))])
        end.send(sid, bytes(size) if head[":method"] != "HEAD" else b"")


class End:
    """One end of an HTTP/2 connection."""

    def __init__(self, reader, writer, client, settings=None):
        self.reader, self.writer = reader, writer
        self.h2 = h2.connection.H2Connection(h2.config.H2Configuration(client, header_encoding="utf-8"))
        self.h2.initiate_connection()
        if settings:
            self.h2.update_settings(settings)
        self.left, self.got, self.reset = {}, {}, {}
        self.gone = self.over = False  # after its goodbye, after it closed
        self.on_request = None
        self.side, self.preface = lane.Side(), not client
        self.reading, self.deaf = asyncio.Event(), False
        self.reading.set()
        self.changed = asyncio.Condition()
        self.flush()

    def flush(self):
        self.writer.write(self.h2.data_to_send())

    def raw(self, data):
        self.flush()
        self.writer.write(data)

    def send(self, sid, data, end=True):
        self.left[sid] = [memoryview(data), end]
        self.pump()

    def pump(self):
        for sid, item in list(self.left.items()):
            try:
                while item[0] and (room := min(16384, self.h2.local_flow_control_window(sid))) > 0:
                    self.h2.send_data(sid, bytes(item[0][:room]))
                    item[0] = item[0][room:]
                if not item[0]:
                    if item[1]:
                        self.h2.end_stream(sid)
                    del self.left[sid]
            except (h2.exceptions.ProtocolError, KeyError):
                self.left.pop(sid, None)
        self.flush()

    async def run(self):
        with contextlib.suppress(OSError):
            while await self.reading.wait() and (data := await self.reader.read(65536)):
                if self.deaf:
                    continue
                if self.preface:
                    self.h2.receive_data(data[:24])
                    self.preface, data = False, data[24:]
                for kind, flags, sid, payload in self.side.frames(data):
                    if self.gone and kind == lane.RST:  # h2 takes nothing after a goodbye
                        self.reset[sid] = lane.number(payload)
                    elif not self.gone:
                        for event in self.h2.receive_data(lane.frame(kind, flags, sid, payload)):
                            self.happened(event)
                self.pump()
                await self.writer.drain()
                async with self.changed:
                    self.changed.notify_all()
        self.over = True
        async with self.changed:
            self.changed.notify_all()
        self.writer.close()

    def happened(self, event):
        if isinstance(event, h2.events.RequestReceived):
            self.on_request(event.stream_id, dict(event.headers))
        elif isinstance(event, h2.events.ResponseReceived):
            self.got[event.stream_id] = [dict(event.headers), 0, False]
        elif isinstance(event, h2.events.DataReceived):
            if event.stream_id in self.got:
                self.got[event.stream_id][1] += len(event.data)
            if event.flow_controlled_length:
                with contextlib.suppress(h2.exceptions.StreamClosedError):
                    self.h2.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
        elif isinstance(event, h2.events.StreamEnded):
            if event.stream_id in self.got:
                self.got[event.stream_id][2] = True
        elif isinstance(event, h2.events.StreamReset):
            self.reset[event.stream_id] = event.error_code
        elif isinstance(event, h2.events.ConnectionTerminated):
            self.gone = True

    def ask(self, path, method="GET", body=None, **more):
        sid = self.h2.get_next_available_stream_id()
        head = [(":method", method), (":scheme", "https"), (":authority", HOST), (":path", path), *more.items()]
        self.h2.send_headers(sid, head, end_stream=body is None)
        if body is not None:
            self.h2.send_data(sid, body, end_stream=True)
        self.flush()
        return sid

    async def until(self, true):
        async with asyncio.timeout(PATIENCE), self.changed:
            await self.changed.wait_for(lambda: true() or self.over)

    async def answered(self, *sids):
        """[status, bytes, whole?] of each, or the number of the error."""
        await self.until(lambda: all(s in self.reset or self.got.get(s, (0, 0, 0))[2] for s in sids))
        return [
            self.reset.get(s, "closed")
            if s in self.reset or s not in self.got
            else [int(self.got[s][0][":status"]), *self.got[s][1:]]
            for s in sids
        ]


class Setup:
    """`async with Setup(Discord()) as it`: a proxy on its own port. it.phoenix() connects."""

    def __init__(self, discord):
        self.discord, self.opened, self.online = discord, 0, True

    async def __aenter__(self):
        lane._broken = False
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        store = certs.CertStore.from_store(FOLDER, "mitmproxy", 2048)
        self.ca = FOLDER / "mitmproxy-ca-cert.pem"
        await self.discord.start(store)
        options = Options(
            confdir=str(FOLDER), listen_host="127.0.0.1", mode=[f"reverse:https://discord.com@{self.port}"]
        )
        self.master = Master(options)
        self.proxies = proxyserver.Proxyserver()
        self.master.addons.add(self.proxies, oncord, next_layer.NextLayer(), tlsconfig.TlsConfig())
        options.update(keep_host_header=True, connection_strategy="lazy", ssl_verify_upstream_trusted_ca=str(self.ca))
        self.real_open = asyncio.open_connection
        asyncio.open_connection = self.open
        self.running = asyncio.create_task(self.master.run())
        async with asyncio.timeout(PATIENCE):
            while not any(s.is_running for s in self.proxies.servers):
                await asyncio.sleep(0.02)
        self.tasks, self.ends = [], []
        return self

    async def open(self, host, port, **more):
        if (host, port) == (HOST, 443):
            self.opened += 1
            if not self.online:
                raise OSError("no network")
            host, port = "127.0.0.1", self.discord.port
        return await self.real_open(host, port, **more)

    async def phoenix(self, settings=None):
        context = ssl.create_default_context(cafile=str(self.ca))
        context.set_alpn_protocols(["h2"])
        reader, writer = await self.real_open("127.0.0.1", self.port, ssl=context, server_hostname=HOST)
        end = End(reader, writer, True, settings)
        self.ends.append(end)
        self.tasks.append(asyncio.create_task(end.run()))
        return end

    async def __aexit__(self, *_):
        asyncio.open_connection = self.real_open
        for end in self.ends:
            end.writer.close()
        await asyncio.gather(*self.tasks)
        await asyncio.sleep(0.05)
        self.master.shutdown()
        self.discord.server.close()
        await self.running
        lane._broken = False


def run(discord, main):
    async def all_of_it():
        async with Setup(discord) as it:
            await main(it)

    asyncio.run(asyncio.wait_for(all_of_it(), 4 * PATIENCE))


def test_pictures():
    """Phoenix opens more connections than it uses. Discord hears of one, and every picture arrives whole."""

    async def main(it):
        others = [await it.phoenix() for _ in range(5)]
        phoenix = await it.phoenix()
        for _ in range(3):
            sids = [phoenix.ask(f"/{i * 211}/a") for i in range(80)]
            assert await phoenix.answered(*sids) == [[200, i * 211, True] for i in range(80)]
        assert await phoenix.answered(phoenix.ask("/700/b", method="HEAD")) == [[200, 0, True]]
        assert it.opened == 1 and len(it.discord.connections) == 1 and not lane._broken
        assert await others[0].answered(others[0].ask("/9/c")) == [[200, 9, True]] and it.opened == 2

    run(Discord(), main)


def test_big_files():
    """A film, while Phoenix reads slowly, and an avatar beside it."""

    async def main(it):
        phoenix = await it.phoenix()
        film, avatar = phoenix.ask("/40000000/film"), phoenix.ask("/3000/avatar")
        assert await phoenix.answered(avatar) == [[200, 3000, True]]
        phoenix.reading.clear()
        await asyncio.sleep(0.3)
        phoenix.reading.set()
        assert await phoenix.answered(film) == [[200, 40_000_000, True]]

    run(Discord(), main)


def test_odd_frames():
    """Padding, answers in many pieces, trailers, another table for the headers."""

    def quirk(discord, end, sid, path):
        end.h2.encoder.header_table_size = 64 if sid % 4 == 1 else 4096
        block = end.h2.encoder.encode([(b":status", b"200"), (b"x-id", b"%d" % sid), (b"x-long", b"x" * 30000)])
        end.raw(lane.frame(lane.HEADERS, 0, sid, block[:10]))
        end.raw(lane.frame(lane.CONTINUATION, 0, sid) + lane.frame(lane.CONTINUATION, 0, sid, block[10:900]))
        end.raw(
            b"".join(lane.frame(lane.CONTINUATION, 0, sid, block[i : i + 9000]) for i in range(900, len(block), 9000))
        )
        end.raw(lane.frame(lane.CONTINUATION, lane.END_HEADERS, sid))
        end.raw(lane.frame(lane.DATA, lane.PADDED, sid, b"\x05" + b"abc" + bytes(5)))
        end.raw(lane.frame(0x42, 0, sid, b"a frame of a new kind"))
        late = end.h2.encoder.encode([(b"x-late", b"1")])
        end.raw(lane.frame(lane.HEADERS, lane.END_HEADERS | lane.END_STREAM, sid, late))
        return True

    async def main(it):
        phoenix = await it.phoenix({h2.settings.SettingCodes.HEADER_TABLE_SIZE: 0})
        sids = [phoenix.ask(f"/3/{i}", accept="image/webp", cookie="c" * 20000) for i in range(20)]
        assert await phoenix.answered(*sids) == [[200, 3, True]] * 20
        assert {phoenix.got[sid][0]["x-long"] for sid in sids} == {"x" * 30000} and it.opened == 1

    run(Discord(quirk, {h2.settings.SettingCodes.HEADER_TABLE_SIZE: 0}), main)


def test_discord_leaves():
    """In the middle of things, or while nobody asks: the next connection works, and one that isn't used is closed."""

    def quirk(discord, end, sid, path):
        if path == "/9/never":
            end.writer.close()
        elif path == "/9/half":
            end.h2.send_headers(sid, [(":status", "200"), ("content-length", "9")])
            end.h2.send_data(sid, b"1234")
            end.flush()
        elif path == "/9/no":
            end.h2.reset_stream(sid, h2.errors.ErrorCodes.INTERNAL_ERROR)
        else:
            return False
        return True

    async def main(it):
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/no")) == [h2.errors.ErrorCodes.INTERNAL_ERROR]
        half = phoenix.ask("/9/half")
        await phoenix.until(lambda: phoenix.got.get(half, (0, 0))[1])
        whole, never = phoenix.ask("/9/whole"), phoenix.ask("/9/never")
        assert await phoenix.answered(whole) == [[200, 9, True]]
        assert await phoenix.answered(half, never) == [h2.errors.ErrorCodes.INTERNAL_ERROR, REFUSED]
        assert phoenix.gone and not lane._broken
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/a")) == [[200, 9, True]]
        it.discord.connections[-1].writer.close()
        await phoenix.until(lambda: phoenix.gone)
        await phoenix.until(lambda: phoenix.over)
        assert phoenix.gone and phoenix.over

    run(Discord(quirk), main)


def test_other_network():
    """The connection is dead, but nobody says so."""

    async def main(it):
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/a")) == [[200, 9, True]]
        it.discord.connections[0].deaf = True
        assert await phoenix.answered(phoenix.ask("/9/b")) == [REFUSED] and phoenix.gone
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/b")) == [[200, 9, True]]

    before, lane.SILENCE = lane.SILENCE, 0.2
    try:
        run(Discord(), main)
    finally:
        lane.SILENCE = before


def test_offline():
    """mitmproxy says it, and the same connection works when the network is back."""

    async def main(it):
        it.online = False
        phoenix = await it.phoenix()
        for path in ("/9/a", "/9/b"):
            assert (await phoenix.answered(phoenix.ask(path)))[0][0] == 502
        it.online = True
        assert await phoenix.answered(phoenix.ask("/9/c")) == [[200, 9, True]]

    run(Discord(), main)


def test_wrong_certificate():
    """Nothing is asked of a server that isn't Discord's."""

    async def main(it):
        phoenix = await it.phoenix()
        assert (await phoenix.answered(phoenix.ask("/9/a")))[0][0] == 502
        assert not it.discord.asked and it.opened == 2

    run(Discord(name="example.com"), main)


def test_old_http():
    async def main(it):
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/a"), phoenix.ask("/8/b")) == [[200, 9, True], [200, 8, True]]

    run(Discord(alpn=("http/1.1",)), main)


def test_upload():
    async def main(it):
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/a", method="POST", body=b"x" * 9000)) == [REFUSED]
        assert not it.discord.asked and phoenix.gone
        phoenix = await it.phoenix()
        assert await phoenix.answered(phoenix.ask("/9/a", method="POST", body=b"x" * 9000)) == [[200, 9, True]]

    run(Discord(), main)


def test_plugin_answers_later():
    """Only that picture waits. An error in oncord's own code ends in mitmproxy's way."""

    def on_cdn(req):
        if req.path == "/9/own":
            return http_traffic.oncord_api.later(lambda: time.sleep(0.3) or http.Response.make(200, b"own"))

    async def main(it):
        phoenix = await it.phoenix()
        own, other = phoenix.ask("/9/own"), phoenix.ask("/9/other")
        assert await phoenix.answered(other) == [[200, 9, True]] and own not in phoenix.got
        assert await phoenix.answered(own) == [[200, 3, True]] and it.discord.asked == ["/9/other"]
        repair = http_traffic._repair_icon
        http_traffic._repair_icon = None
        logging.disable(logging.CRITICAL)
        assert await phoenix.answered(phoenix.ask("/9/b")) == [REFUSED] and lane._broken
        logging.disable(logging.NOTSET)
        http_traffic._repair_icon = repair

    plugin = types.SimpleNamespace(NAME="Test", on_cdn=on_cdn)
    active = http_traffic.plugin_loader.active
    http_traffic.plugin_loader.active = lambda: types.SimpleNamespace(with_hook=lambda hook: [plugin])
    try:
        run(Discord(), main)
    finally:
        http_traffic.plugin_loader.active = active


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("picture lane live ok")
