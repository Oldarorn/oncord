# SPDX-License-Identifier: GPL-3.0-or-later
"""Does the proxy reach Discord? Phoenix only shows its loading screen when it doesn't, so the log says why, and once a
desktop notification too."""

import os
import re
import socket
import sys
import threading
import time
import urllib.request

import notices
from injector import running_loop
from logs import log

NO_ANSWER = 10  # seconds. The system itself gives up after a minute or two
PATIENCE = 20  # seconds from the first failure to the notice
PROXY_WAIT = 60  # seconds from the start in which Phoenix has always asked for something

BAD_CERTIFICATE = "Certificate verify failed"
WRONG_NAME = "hostname mismatch"
# no such name, no network, no way there: the PC is offline
ERRORS = re.compile(r"\[(Errno|WinError) (-?\d+)\]")
OFFLINE = {("Errno", n) for n in "-2 -3 -5 8 50 51 65 100 101 113 11001 11002 11003 11004".split()}
OFFLINE |= {("WinError", n) for n in "1231 10050 10051 10065".split()}
# without these Phoenix stays on its loading screen. Others, like its picture server, only get a line in the log
NEEDED = re.compile(r"(?:(?:ptb\.|canary\.)?discord\.com|gateway[\w-]*\.discord\.gg)")

TITLE = "oncord can't reach Discord"
CERTIFICATE_TEXT = (
    "The answer came with a certificate that your system doesn't trust. Check the date and time on this PC, then your "
    "antivirus, VPN or network filter."
)
SIGN_IN_TEXT = (
    "Something else on this network answered instead of Discord. Some networks, as in hotels, have a sign-in page: open "
    "your browser and sign in there first."
)
BLOCKED_TEXT = (
    "If Discord works without oncord, a firewall or VPN may only let Discord through. Allow oncord there too, "
    "its program is {}."
).format("oncord-proxy.exe" if os.name == "nt" else "python in oncord's folder")
PROXY_TITLE = "Discord isn't using oncord"
PROXY_TEXT = (
    "This PC has a proxy set, and Discord goes through it instead of oncord. If you don't need it for Discord, add "
    "discord.com and discord.gg to the proxy's exceptions."
)

_said = {}  # (host, why) -> when the log last got it
_open = {}  # id of a connection that isn't ready yet -> its timer
_timers = {}  # "failed" or "proxy" -> the timer of its notice
_state = {"asked": False, "reached": False, "told": False, "text": None}


def _later(name, seconds, fn):
    _timers[name] = timer = threading.Timer(seconds, fn)
    timer.daemon = True
    timer.start()


def _cancel(name):
    timer = _timers.pop(name, None)
    if timer:
        timer.cancel()


def _tell(title, text):
    if not _state["told"] and notices.DESKTOP_ALERTS:
        _state["told"] = True
        # not in Discord, which may show nothing yet
        threading.Thread(
            target=notices.desktop_notify, args=(text,), kwargs={"title": title}, daemon=True, name="oncord-reach"
        ).start()


def _name_found():
    """A silent name server looks like a firewall for the first half minute."""
    try:
        return bool(socket.getaddrinfo("discord.com", 443))
    except OSError:
        return False


def _tell_why():
    _timers.pop("failed", None)
    if not _state["reached"] and _name_found() and not _state["reached"] and _state["text"]:
        _tell(TITLE, _state["text"])


def _offline(why):
    errors = ERRORS.findall(why)  # one for each address that was tried
    return bool(errors) and OFFLINE.issuperset(errors)


def _failed(server, why):
    """Each reason is in the log at most once a minute for a host. No notice once Discord was reached: then it's only
    the network."""
    host, now = (server.address or ("Discord",))[0], time.monotonic()
    said = host, re.sub(r"\(.*?\)", "", why)  # without the addresses, which change
    if now - _said.get(said, -60) >= 60:
        _said[said] = now
        log.warning("can't reach %s: %s", host, why)
    if _state["reached"] or not NEEDED.fullmatch(host):
        return
    if _offline(why):
        _state["text"] = None
        _cancel("failed")
        return
    certificate = why.startswith(BAD_CERTIFICATE)
    _state["text"] = (
        SIGN_IN_TEXT if certificate and WRONG_NAME in why else CERTIFICATE_TEXT if certificate else BLOCKED_TEXT
    )
    if "failed" not in _timers:
        _later("failed", PATIENCE, _tell_why)


def _ended(server):
    timer = _open.pop(server.id, None)
    if timer:
        timer.cancel()


def _not_reached(server):
    _ended(server)
    if server.error and server.error != "connection cancelled":  # that was Phoenix, or it was closed
        _failed(server, server.error)
    # with a note of the error, mitmproxy answers all that Phoenix asks later with it, though you are online again
    server.error = None


def _no_answer(server):
    # a reload of oncord can have come in between
    now = sys.modules.get(__name__)
    if now and server.id in now._open:
        now._failed(server, f"no answer in {NO_ANSWER} seconds")


def server_connect(data):
    _state["asked"] = True
    loop = running_loop()
    if loop:
        _open[data.server.id] = loop.call_later(NO_ANSWER, _no_answer, data.server)


def server_connect_error(data):
    _not_reached(data.server)


def tls_failed_server(data):
    _not_reached(data.conn)


def tls_established_server(data):
    _ended(data.conn)
    if NEEDED.fullmatch((data.conn.address or ("",))[0]):
        _state["reached"] = True
        _cancel("failed")


def server_disconnected(data):
    _ended(data.server)


def proxy_set():
    """Is a proxy set for Discord, in the system or in HTTPS_PROXY?"""
    found = urllib.request.getproxies()
    return bool(found.get("https") or found.get("all")) and not urllib.request.proxy_bypass("discord.com")


def _past_oncord():
    _timers.pop("proxy", None)
    if not _state["asked"]:
        log.warning("Discord asked oncord for nothing, it uses the proxy that is set on this PC")
        _tell(PROXY_TITLE, PROXY_TEXT)


def start():
    for name in list(_timers):  # of the oncord before a reload
        _cancel(name)
    upstream = sys.modules.get("upstream")  # not there without proxy_run.py
    if upstream and upstream.problem:
        log.warning(
            "the system's certificates couldn't be read (%s), so only mitmproxy's list counts", *upstream.problem
        )
    elif upstream:
        log.info("certificates: mitmproxy's list and %d of this system", len(upstream.trusted))
    if proxy_set():
        log.info("a proxy is set on this PC. What Discord sends there doesn't pass oncord")
        _later("proxy", PROXY_WAIT, _past_oncord)
