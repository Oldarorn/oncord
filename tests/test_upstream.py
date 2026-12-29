# SPDX-License-Identifier: GPL-3.0-or-later
"""core/upstream.py: the proxy trusts what the system trusts and nothing else, its first message to Discord fits in one
packet, and an address that doesn't answer holds nothing up."""

import asyncio
import contextlib
import datetime
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.request
from http.client import HTTPSConnection
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import parity_common  # noqa: F401  (temp folders)

import proxy_args
import upstream

X509 = upstream.crypto.X509

TMP = Path(tempfile.mkdtemp())
PEM, DER = serialization.Encoding.PEM, serialization.Encoding.DER
ADDON = """
def server_connect(data):
    data.server.address = ("127.0.0.1", {port})

def tls_failed_server(data):
    print(data.conn.error, flush=True)
"""


def signed(name, by=None, authority=None, days=2, use=None):
    """(certificate, key), signed by itself or by another such pair. Like an antivirus' one, without key identifiers."""
    authority = not by if authority is None else authority
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(by[0].subject if by else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=9))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.BasicConstraints(authority, None), True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name), x509.DNSName("localhost")]), False)
    )
    if use:
        made = made.add_extension(x509.ExtendedKeyUsage([use]), False)
    return made.sign(by[1] if by else key, hashes.SHA256()), key


FILTER = signed("Made-up antivirus")
OTHER = signed("Somebody else")
BELOW = signed("Below the made-up antivirus", FILTER, authority=True)
CLIENTS = x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH
MAIL = x509.oid.ExtendedKeyUsageOID.EMAIL_PROTECTION


class PretendDiscord:
    """Its certificate is from `by`, for `name`. Notes how long the first message is."""

    def __init__(self, by, name="discord.com", group=None, **more):
        cert, key = signed(name, by, **more)
        file = TMP / f"{cert.serial_number}.pem"
        private = key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        file.write_bytes(private + cert.public_bytes(PEM))
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(file)
        if group:
            self.context.set_ecdh_curve(group)
        self.first = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                plain, _ = self.listener.accept()
            except OSError:
                return
            try:
                with plain:  # also closed after an error, or the one who asked would wait
                    head = plain.recv(5, socket.MSG_PEEK)  # Windows has no MSG_WAITALL with it
                    while 0 < len(head) < 5:
                        head = plain.recv(5, socket.MSG_PEEK)
                    self.first.append(5 + int.from_bytes(head[3:], "big"))
                    tls = self.context.wrap_socket(plain, server_side=True)
                with tls:
                    tls.recv(4096)
                    tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nhi")
            except OSError:
                pass


def asked(server, system):
    """What Phoenix gets through oncord's real proxy, on a system that trusts `system`: (status, the proxy's words)."""
    with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        s.close()
        tmp = Path(tmp)
        (tmp / "system.pem").write_bytes(b"# a comment\n" + b"".join(c.public_bytes(PEM) for c, _ in system))
        (tmp / "addon.py").write_text(ADDON.format(port=server.port))
        proxy = subprocess.Popen(
            proxy_args.command(tmp / "ca", port, tmp / "addon.py"),
            env=dict(os.environ, SSL_CERT_FILE=str(tmp / "system.pem")),
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            for _ in range(200):
                try:
                    plain = socket.create_connection(("127.0.0.1", port), timeout=20)
                    break
                except OSError:
                    threading.Event().wait(0.05)
            ours = ssl.create_default_context(cafile=tmp / "ca" / "mitmproxy-ca-cert.pem")
            with plain, ours.wrap_socket(plain, server_hostname="discord.com") as tls:
                tls.sendall(b"GET / HTTP/1.1\r\nHost: discord.com\r\nConnection: close\r\n\r\n")
                answer = b"".join(iter(lambda: tls.recv(4096), b""))
        finally:
            proxy.terminate()
            said = proxy.communicate(timeout=20)[0]
    return int(answer.split()[1]), said


def test_trusts_what_the_system_trusts():
    if sys.platform != "linux":
        return  # SSL_CERT_FILE stands for the system here
    server = PretendDiscord(FILTER)
    assert asked(server, [OTHER, FILTER]) == (200, "")
    assert max(server.first) < 1200, "one packet, also through a VPN"


def test_only_the_authority_below_is_listed():
    """As a company may do it. Everything else is still checked."""
    if sys.platform != "linux":
        return
    assert asked(PretendDiscord(BELOW), [BELOW]) == (200, "")
    mail = signed("Only for mail", FILTER, authority=True, use=MAIL)
    for server, why in (
        (PretendDiscord(BELOW, "example.com"), "hostname mismatch"),
        (PretendDiscord(BELOW, days=-1), "expired"),
        (PretendDiscord(BELOW, use=CLIENTS), "purpose"),
        (PretendDiscord(mail), "purpose"),
        (PretendDiscord(FILTER), "issuer"),
    ):
        status, said = asked(server, [BELOW, mail])
        assert status == 502 and "Certificate verify failed" in said and why in said, (status, said, why)


def test_refuses_all_others():
    if sys.platform != "linux":
        return
    for server in (PretendDiscord(FILTER), PretendDiscord(OTHER, "example.com")):
        status, said = asked(server, [OTHER])
        assert status == 502 and "Certificate verify failed" in said, (status, said)


def system(platform, **more):
    with mock.patch.object(sys, "platform", platform), mock.patch.dict(vars(upstream), more):
        return [x.to_cryptography().subject.rfc4514_string() for x in upstream.system_certificates()]


def test_windows_store():
    der = {name: signed(name)[0].public_bytes(DER) for name in ("all", "web", "mail", "refused")}
    stores = {
        "ROOT": [
            (der["all"], "x509_asn", True),
            (der["web"], "x509_asn", {upstream.SERVERS}),
            (der["mail"], "x509_asn", {"1.3.6.1.5.5.7.3.4"}),
            (der["refused"], "x509_asn", True),
            (b"broken", "x509_asn", True),
            (der["all"], "pkcs_7_asn", True),
        ],
        "Disallowed": [(der["refused"], "x509_asn", True)],
    }
    assert system("win32", ssl=types.SimpleNamespace(enum_certificates=stores.get)) == ["CN=all", "CN=web"]


def mac(found, answer):
    """The certificates taken over, and those that macOS was asked about. answer(certificate) -> its exit status"""
    seen = []

    def run(command, timeout, **_):
        assert 0 < timeout <= upstream.MAC_TIME
        if command[1] == "find-certificate":
            return types.SimpleNamespace(stdout=b"".join(found), returncode=0)
        assert command[1] == "verify-cert"
        seen.append(Path(command[-1]).read_bytes())
        return types.SimpleNamespace(stdout=b"", returncode=answer(seen[-1], timeout))

    with mock.patch.object(subprocess, "run", run):
        return system("darwin"), seen


def test_mac_keychains():
    trusted, not_trusted = signed("trusted"), signed("not trusted")
    site = signed("a site", by=trusted)
    pem = [pair[0].public_bytes(PEM).strip() for pair in (not_trusted, trusted, site, trusted)]
    good, seen = mac(pem, lambda file, _: int(file != pem[1]))
    assert good == ["CN=trusted"] and sorted(seen) == sorted(pem[:2]), "each authority once, nothing else"


def test_mac_undecodable_name():
    good = signed("Good")[0]
    der = good.public_bytes(DER).replace(b"\x0c\x04Good", b"\x0c\x04G\xff\xfed")
    broken = ssl.DER_cert_to_PEM_cert(der).encode()
    assert mac([broken, good.public_bytes(PEM)], lambda *_: 0)[0] == ["CN=Good"]


def test_mac_hangs():
    pem = [signed(f"c{i}")[0].public_bytes(PEM).strip() for i in range(12)]

    def answer(file, timeout):
        if file in pem[2:4]:
            time.sleep(timeout)
            raise subprocess.TimeoutExpired("security", timeout)
        return 0

    started = time.monotonic()
    with mock.patch.object(upstream, "MAC_TIME", 0.6):
        good, _ = mac(pem, answer)
    assert good == [f"CN=c{i}" for i in range(12) if i not in (2, 3)] and time.monotonic() - started < 3


def test_unreadable():
    for error in (FileNotFoundError, subprocess.TimeoutExpired("security", 1), ValueError):
        with mock.patch.object(subprocess, "run", side_effect=error):
            assert system("darwin") == [] and len(upstream.problem) == 1
    assert system("linux", _linux=list) == [] and not upstream.problem


@contextlib.contextmanager
def plugins_trust(*pairs, platform=sys.platform):
    """As after prepare(), on a system that trusts these. On Windows Python's own context stands for truststore's, with
    the certificates in it that Windows would have in its store."""
    before, plain_context = ssl._create_default_https_context, ssl.create_default_context

    def context():
        made = plain_context()
        if platform == "win32":
            made.load_verify_locations(cadata=b"".join(c.public_bytes(DER) for c, _ in pairs))
            made.verify_flags &= ~ssl.VERIFY_X509_STRICT  # as Windows
        return made

    with (
        mock.patch.object(upstream, "sys", types.SimpleNamespace(platform=platform)),
        mock.patch.object(ssl, "create_default_context", context),
        mock.patch.object(upstream, "system_certificates", lambda: [X509.from_cryptography(c) for c, _ in pairs]),
        mock.patch.object(HTTPSConnection, "connect", upstream._plain_connect),
    ):
        try:
            upstream.prepare()
            yield
        finally:
            ssl._create_default_https_context = before
            upstream.trusted.clear()
            upstream._kept.clear()


def ask(server):
    with urllib.request.build_opener().open(f"https://localhost:{server.port}/", timeout=20) as answer:
        return answer.read()


def refused(server):
    try:
        ask(server)
    except urllib.error.URLError as error:
        return isinstance(error.reason, ssl.SSLCertVerificationError)
    return False


SYSTEMS = {sys.platform, "win32"}  # the Windows way is tried everywhere


def test_plugins_requests():
    for platform in SYSTEMS:
        server = PretendDiscord(FILTER, "localhost")
        with plugins_trust(FILTER, platform=platform):
            assert ask(server) == ask(server) == b"hi"
            assert len(server.first) == 2 and max(server.first) < 1200, "one packet"
            assert refused(PretendDiscord(OTHER, "localhost"))
        with plugins_trust(OTHER, platform=platform):
            assert refused(server) and len(server.first) == 3, "a bad certificate isn't asked for again"


def test_plugins_servers_without_the_key_group():
    for platform in SYSTEMS:
        with plugins_trust(FILTER, platform=platform):
            for group in ("prime256v1", "secp384r1"):
                server = PretendDiscord(FILTER, "localhost", group)
                assert ask(server) == b"hi" and len(server.first) == 2, group
                assert refused(PretendDiscord(OTHER, "localhost", group)), group


def test_one_context_is_kept():
    with plugins_trust(FILTER, platform="linux"):
        kept = ssl._create_default_https_context()
        assert ssl._create_default_https_context() is kept, "made once"
        kept.check_hostname = False
        assert ssl._create_default_https_context().check_hostname, "nobody can switch the check off for all"


def test_on_windows_too():
    """truststore's context keeps the real one inside, and one of its own can't do two handshakes at once."""

    inner = mock.Mock()
    made = types.SimpleNamespace(_ctx=inner, check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    with (
        mock.patch.object(sys, "platform", "win32"),
        mock.patch.object(ssl, "create_default_context", lambda: made),
    ):
        assert upstream._python_context() is made and made.one_group and not upstream._kept
    inner.set_ecdh_curve.assert_called_once_with("X25519")


def test_plugins_and_a_silent_address():
    server = PretendDiscord(FILTER, "localhost")
    tried, real = [], socket.socket.connect

    class Socket(socket.socket):
        def connect(self, address):
            tried.append((address[0], self.gettimeout()))
            if address[0] == "::1":
                raise TimeoutError
            real(self, address)

    both = [
        (socket.AF_INET6, 1, 6, "", ("::1", server.port, 0, 0)),
        (socket.AF_INET, 1, 6, "", ("127.0.0.1", server.port)),
    ]
    with (
        plugins_trust(FILTER),
        mock.patch.object(socket, "getaddrinfo", lambda *_, **__: both),
        mock.patch.object(socket, "socket", Socket),
    ):
        assert ask(server) == b"hi"
        assert tried == [("::1", upstream.FIRST_TRY), ("127.0.0.1", upstream.FIRST_TRY)]
        with upstream._open(("localhost", server.port), 7) as s:
            assert s.gettimeout() == 7, "the caller's own again"
        with mock.patch.object(socket, "AF_INET6", 99):  # this system has no such kind
            both[0] = (99, *both[0][1:])
            assert ask(server) == b"hi"
        with upstream._open(("localhost", server.port), socket._GLOBAL_DEFAULT_TIMEOUT) as s:
            assert s.gettimeout() == socket.getdefaulttimeout()


def test_an_address_that_never_answers():
    async def connect():
        loop = asyncio.get_running_loop()
        upstream.use_every_address(loop)
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        real = loop.sock_connect

        async def sock_connect(sock, address):
            await (asyncio.sleep(60) if address[0] == "127.0.0.9" else real(sock, address))

        async def getaddrinfo(*_, **__):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ("127.0.0.9", "127.0.0.1")]

        loop.sock_connect, loop.getaddrinfo = sock_connect, getaddrinfo
        _, writer = await asyncio.wait_for(asyncio.open_connection("discord.com", port, local_addr=None), 10)
        assert writer.get_extra_info("peername")[0] == "127.0.0.1"
        writer.close()
        server.close()

    asyncio.run(connect())


if __name__ == "__main__":
    test_trusts_what_the_system_trusts()
    test_only_the_authority_below_is_listed()
    test_refuses_all_others()
    test_windows_store()
    test_mac_keychains()
    test_mac_undecodable_name()
    test_mac_hangs()
    test_unreadable()
    test_plugins_requests()
    test_plugins_servers_without_the_key_group()
    test_one_context_is_kept()
    test_on_windows_too()
    test_plugins_and_a_silent_address()
    test_an_address_that_never_answers()
    print("upstream ok")
