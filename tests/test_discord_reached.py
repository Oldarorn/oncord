# SPDX-License-Identifier: GPL-3.0-or-later
"""core/discord_reached.py: why Discord isn't reached, in the log and in one notification."""

import asyncio
from types import SimpleNamespace
from unittest import mock

from mitmproxy import connection

import parity_common  # noqa: F401  (loads oncord with temp folders)

import discord_reached
import oncord

BAD = "Certificate verify failed: self-signed certificate"
REFUSED = "[Errno 111] Connect call failed ('162.159.128.233', 443)"


def server(error=None, host="discord.com"):
    made = connection.Server(address=(host, 443))
    made.error = error
    return made


class Timer:
    """Runs out when run() is done with its steps, unless it was cancelled."""

    made = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn = seconds, fn

    def start(self):
        self.made.append(self)

    def cancel(self):
        if self in self.made:
            self.made.remove(self)


def run(steps, name_found=True):
    """What the log and the notifications say."""
    Timer.made.clear()
    for kept in (discord_reached._said, discord_reached._open, discord_reached._timers):
        kept.clear()
    discord_reached._state.update(asked=False, reached=False, told=False, text=None)
    thread = lambda target, args, kwargs, **_: SimpleNamespace(start=lambda: target(*args, **kwargs))  # noqa: E731
    with (
        mock.patch.object(discord_reached.log, "warning") as warning,
        mock.patch.object(discord_reached.notices, "DESKTOP_ALERTS", True),
        mock.patch.object(discord_reached.notices, "desktop_notify") as shown,
        mock.patch.object(discord_reached, "threading", SimpleNamespace(Timer=Timer, Thread=thread)),
        mock.patch.object(discord_reached, "_name_found", lambda: name_found),
    ):
        steps()
        for timer in list(Timer.made):
            timer.fn()
    return [c[0][0] % c[0][1:] for c in warning.call_args_list], [c[0][0] for c in shown.call_args_list]


def fail(error, times=1, host="discord.com"):
    for _ in range(times):
        made = server(error, host)
        oncord.server_connect_error(SimpleNamespace(server=made))
        assert made.error is None


def test_certificate():
    def steps():
        for _ in range(3):
            made = server(BAD)
            oncord.tls_failed_server(SimpleNamespace(conn=made))
            assert made.error is None
        assert [timer.seconds for timer in Timer.made] == [discord_reached.PATIENCE]

    assert run(steps) == ([f"can't reach discord.com: {BAD}"], [discord_reached.CERTIFICATE_TEXT])


def test_sign_in_page():
    assert run(lambda: fail("Certificate verify failed: hostname mismatch"))[1] == [discord_reached.SIGN_IN_TEXT]


def test_only_what_phoenix_needs():
    for host in ("cdn.discordapp.com", "example.com", "discord.com.example.com", "remote-auth-gateway.discord.gg"):
        said, shown = run(lambda host=host: fail(BAD, host=host))
        assert len(said) == 1 and not shown, host
    for host in ("ptb.discord.com", "canary.discord.com", "gateway.discord.gg", "gateway-us-east1-b.discord.gg"):
        assert run(lambda host=host: fail(BAD, host=host))[1], host

    def pictures_work():
        fail(BAD)
        oncord.tls_established_server(SimpleNamespace(conn=server(host="cdn.discordapp.com")))

    assert run(pictures_work)[1], "Phoenix still can't load"


def test_reached_after_all():
    def steps():
        fail(BAD)
        oncord.tls_established_server(SimpleNamespace(conn=server()))
        assert not Timer.made

    assert run(steps)[1] == []


def test_silent_name_server():
    """10 seconds without an answer come first, then the system says that it found no name."""

    def steps():
        silent = server()
        discord_reached._open[silent.id] = mock.Mock()
        discord_reached._no_answer(silent)
        assert Timer.made
        silent.error = "[Errno -3] Temporary failure in name resolution"
        oncord.server_connect_error(SimpleNamespace(server=silent))
        assert not Timer.made

    said, shown = run(steps)
    assert [line.partition(": ")[2] for line in said] == [
        "no answer in 10 seconds",
        "[Errno -3] Temporary failure in name resolution",
    ] and not shown
    assert run(lambda: fail("no answer in 10 seconds"), name_found=False)[1] == [], "it's still silent"


def test_reload():
    """What waited in the oncord before a reload goes on in the new one, and starts nothing in the old."""
    older = vars(discord_reached)["_no_answer"]

    def steps():
        silent, gone = server(), server()
        for made in (silent, gone):
            discord_reached._open[made.id] = mock.Mock()
        fail(REFUSED)
        assert len(Timer.made) == 1
        newer = SimpleNamespace(_open={silent.id: mock.Mock()}, _failed=mock.Mock())
        with mock.patch.dict(oncord.sys.modules, discord_reached=newer):
            older(silent)
            older(gone)
        newer._failed.assert_called_once_with(silent, "no answer in 10 seconds")
        with mock.patch.object(discord_reached, "proxy_set", lambda: False):
            discord_reached.start()
        assert not Timer.made and not discord_reached._timers

    assert run(steps)[1] == []
    assert {"_state", "_open", "_timers"} == set(oncord.LEARNED["discord_reached"])


def test_blocked():
    assert run(lambda: fail(REFUSED, 3)) == ([f"can't reach discord.com: {REFUSED}"], [discord_reached.BLOCKED_TEXT])


def test_offline():
    for error in (
        "[Errno -2] Name or service not known",
        "[Errno -3] Temporary failure in name resolution",
        "[Errno 8] nodename nor servname provided, or not known",
        "[Errno 11001] getaddrinfo failed",
        "Multiple exceptions: [Errno 101] Connect call failed ('::1', 443, 0, 0), [Errno 101] Connect call failed",
        "[WinError 1231] The network location cannot be reached",
    ):
        said, shown = run(lambda error=error: fail(error))
        assert len(said) == 1 and not shown, "being offline needs no notice: " + error


def test_partly_offline():
    """No IPv6 at all is normal, and says nothing about the IPv4 that a firewall refuses."""
    for error in (
        f"Multiple exceptions: {REFUSED}, [Errno 101] Connect call failed ('2606:4700::1', 443, 0, 0)",
        "Multiple exceptions: [Errno 101] Connect call failed ('::1', 443), [WinError 1225] refused",
    ):
        assert run(lambda error=error: fail(error))[1] == [discord_reached.BLOCKED_TEXT]


def test_unreadable_list():
    upstream = SimpleNamespace(problem=["ValueError"], trusted=[])
    with (
        mock.patch.dict(oncord.sys.modules, upstream=upstream),
        mock.patch.object(discord_reached, "proxy_set", lambda: False),
    ):
        said, shown = run(discord_reached.start)
    assert len(said) == 1 and "(ValueError)" in said[0] and not shown


def test_phoenix_gave_up():
    assert run(lambda: fail("connection cancelled")) == ([], [])


def test_reached_before():
    def steps():
        oncord.tls_established_server(SimpleNamespace(conn=server()))
        fail(REFUSED)

    assert run(steps) == ([f"can't reach discord.com: {REFUSED}"], [])


def test_no_answer():
    async def connect():
        silent, quick = server(), server()
        for made in (silent, quick):
            oncord.server_connect(SimpleNamespace(server=made))
        oncord.tls_established_server(SimpleNamespace(conn=quick))
        discord_reached._state["reached"] = False  # quick's
        await asyncio.sleep(0.1)
        oncord.server_disconnected(SimpleNamespace(server=silent))
        assert not discord_reached._open

    with mock.patch.object(discord_reached, "NO_ANSWER", 0.02):
        said, shown = run(lambda: asyncio.run(connect()))
    assert said == ["can't reach discord.com: no answer in 0.02 seconds"] and shown == [discord_reached.BLOCKED_TEXT]


def test_a_proxy_on_this_pc():
    def set_to(found, bypass=False):
        return mock.patch.multiple(
            discord_reached.urllib.request,
            getproxies=lambda: found,
            proxy_bypass=lambda host: bypass and host == "discord.com",
        )

    with set_to({"https": "http://a:1"}):
        said, shown = run(discord_reached.start)
        assert len(said) == 1 and shown == [discord_reached.PROXY_TEXT]
        assert run(lambda: (discord_reached._state.update(asked=True), discord_reached.start())) == ([], []), (
            "Phoenix goes past it"
        )
    for found, bypass in (({}, False), ({"http": "http://a:1"}, False), ({"https": "http://a:1"}, True)):
        with set_to(found, bypass):
            assert run(discord_reached.start) == ([], [])


if __name__ == "__main__":
    test_certificate()
    test_sign_in_page()
    test_only_what_phoenix_needs()
    test_reached_after_all()
    test_silent_name_server()
    test_reload()
    test_blocked()
    test_offline()
    test_partly_offline()
    test_unreadable_list()
    test_phoenix_gave_up()
    test_reached_before()
    test_no_answer()
    test_a_proxy_on_this_pc()
    print("discord reached ok")
