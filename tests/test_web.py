# SPDX-License-Identifier: GPL-3.0-or-later
"""Where an address may lead: core/web.py, and what uses it."""

import contextlib
import http.server
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from parity_common import P

import downloads
import pictures
import plugin_tools
import web


def moves(first, to, before=None, anywhere=False):
    split = urllib.parse.urlsplit
    return web._may_move(split(first).hostname, split(before or first), split(to), anywhere)


def test_where_an_address_may_lead():
    page = "https://a.example/x"
    assert moves(page, "https://a.example/y") and moves("https://a.example/x", "https://www.a.example/y")
    assert moves("http://a.example/x", page), "from http to https"
    assert not moves(page, "http://a.example/y"), "but never back"
    assert not moves(page, "http://a.example/y", anywhere=True)
    assert not moves(page, "file:///etc/hostname", anywhere=True) and not moves(page, "ftp://a.example/", anywhere=True)
    for other in ("https://b.example/x", "https://a.example.b.example/", "https://ba.example/", "https://127.0.0.1/"):
        assert not moves(page, other), other
        assert moves(page, other, anywhere=True), other


def test_known_moves():
    release, files = "https://github.com/o/r/releases/download/v1/f", "https://release-assets.githubusercontent.com/f"
    assert moves(release, files)
    assert not moves(release, "https://githubusercontent.com.example/f")
    cover, archive = "https://coverartarchive.org/release/1", "https://archive.org/download/1/index.json"
    assert moves(cover, archive)
    assert moves(cover, "https://ia80.us.archive.org/1/index.json", before=archive), "it moves twice"
    assert not moves(archive, "https://ia80.us.archive.org/1"), "only from there"


def fails(kind, fn, *args, **more):
    try:
        fn(*args, **more)
    except kind:
        return True
    return False


@contextlib.contextmanager
def servers():
    """(address of one that answers every request with a move to the other, address of the other, what the other got)"""
    got = []

    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(dict(self.headers))
            self.send_response(200)
            self.send_header("content-length", "5")
            self.end_headers()
            self.wfile.write(b"other")

        def log_message(self, *_):
            pass

    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)

    class First(Other):
        def do_GET(self):
            self.send_response(302)
            self.send_header("location", f"http://127.0.0.1:{other.server_port}/x")
            self.end_headers()

        do_PUT = do_POST = do_GET

    first = http.server.ThreadingHTTPServer(("127.0.0.1", 0), First)
    for server in (first, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://localhost:{first.server_port}/a", f"http://127.0.0.1:{other.server_port}/x", got
    finally:
        for server in (first, other):
            server.shutdown()
            server.server_close()


def test_another_host_is_not_asked():
    place = Path(tempfile.mkdtemp())
    downloads.folder = lambda: place
    with servers() as (first, other, got):
        for load in (plugin_tools.download, pictures.fetch, lambda url: downloads.save(url, "a.txt")):
            assert fails(OSError, load, first)
        assert not got and not list(place.iterdir())
        assert plugin_tools.download(other) == b"other"
        assert plugin_tools.download(first, anywhere=True) == b"other", "an address the user typed"


def test_a_login_never_moves():
    with servers() as (first, _other, got):
        for method in ("GET", "PUT", "POST"):
            assert P["SpotifyControls"].spotify(method, first, "TOKEN")[0] == 302
        req = urllib.request.Request(first, headers={"authorization": "x"})
        assert fails(urllib.error.HTTPError, web.open_url, req, 5, follow=False)
        assert not got


def test_only_web_addresses():
    file = Path(tempfile.mkdtemp()) / "a"
    file.write_text("x")
    assert fails(ValueError, plugin_tools.download, file.as_uri(), anywhere=True)


def test_a_download_has_an_end():
    kept, plugin_tools.MOST_BYTES = plugin_tools.MOST_BYTES, 4
    with servers() as (_first, other, _got):
        assert fails(OSError, plugin_tools.download, other)
        assert plugin_tools.download(other, limit=3) == b"oth"
    plugin_tools.MOST_BYTES = kept


def test_put_is_only_for_the_storage_server():
    for url in ("http://up.example/1", "https://discord.com/api/v9/x", "https://ptb.discord.com/x", None):
        assert fails(OSError, plugin_tools.put, url, b"x", {}), url


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("web ok")
