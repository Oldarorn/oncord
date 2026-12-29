# SPDX-License-Identifier: GPL-3.0-or-later
"""Opens web addresses. Where an address leads is followed only to the same host and never away from https: another
host would get to see your IP address. Standard library only, as the updater needs it."""

import urllib.parse
import urllib.request

# host -> where it keeps its files, and may send us on to
KNOWN_MOVES = {
    "github.com": ("githubusercontent.com",),  # the files of a release
    "coverartarchive.org": ("archive.org",),
}


def _belongs(host, domain):
    return f".{host}".endswith(f".{domain}")


def _may_move(first, before, after, anywhere):
    """first: the host that was asked. before, after: split addresses."""
    if after.scheme not in ("https", "http") or (after.scheme == "http" and before.scheme == "https"):
        return False
    host, first = after.hostname or "", first.lower()
    same = host.removeprefix("www.") == first.removeprefix("www.")
    return anywhere or same or any(_belongs(host, domain) for domain in KNOWN_MOVES.get(first, ()))


class _Moves(urllib.request.HTTPRedirectHandler):
    def __init__(self, follow, anywhere):
        self.follow, self.anywhere = follow, anywhere

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """None: the answer counts as an HTTPError."""
        split = urllib.parse.urlsplit
        if not self.follow or not _may_move(req.origin_req_host, split(req.full_url), split(newurl), self.anywhere):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(req, timeout, follow=True, anywhere=False):
    """OSError if it fails. follow=False: with a login, which mustn't go anywhere else. anywhere: for an address the
    user typed, which may lead to any other."""
    if urllib.parse.urlsplit(req.full_url).scheme not in ("https", "http"):
        raise ValueError("not a web address")  # urllib would open file:// too
    return urllib.request.build_opener(_Moves(follow, anywhere)).open(req, timeout=timeout)
