# SPDX-License-Identifier: GPL-3.0-or-later
"""How the proxy connects to Discord: so that it works wherever Discord alone does. Used by proxy_run.py."""

import functools
import http.client
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography import x509
from mitmproxy.addons.tlsconfig import TlsConfig
from OpenSSL import SSL, crypto

# as in launchers/common.sh
FILES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)
PEM = re.compile(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)
SERVERS = "1.3.6.1.5.5.7.3.1"  # what a certificate may be for: websites

# Discord's own ones. OpenSSL would add a post-quantum key of 1200 bytes, and then its first message no longer fits in
# one packet, which some filters, routers and VPNs can't cope with.
KEY_GROUPS = b"X25519:P-256:P-384"
SECOND_ADDRESS = 0.25  # seconds until the next address is tried as well
FIRST_TRY = 1.5  # seconds for the first IPv6 and the first IPv4 address, in the plugins' own requests
MAC_TIME = 3  # seconds for all questions to macOS. The launcher waits 10 for the proxy

trusted = []  # the system's certificates, as X509
problem = []  # why they couldn't be read


def _linux():
    for file in (os.environ.get("SSL_CERT_FILE"), *FILES):
        if file and os.path.isfile(file):
            with open(file, "rb") as f:
                return PEM.findall(f.read())
    return []


def _windows():
    refused = {der for der, _, _ in ssl.enum_certificates("Disallowed")}
    return [
        der
        for der, kind, use in ssl.enum_certificates("ROOT")
        if kind == "x509_asn" and der not in refused and (use is True or SERVERS in use)
    ]


def _signs_itself(pem):
    try:
        found = x509.load_pem_x509_certificate(pem)
        return found.subject == found.issuer  # a name that can't be decoded only shows here
    except ValueError:
        return False


def _mac():
    """Those added on this Mac. A keychain also has certificates that nobody trusts, so macOS is asked about each."""
    end = time.monotonic() + MAC_TIME

    def ask(*command):
        left = end - time.monotonic()
        return subprocess.run(["/usr/bin/security", *command], capture_output=True, timeout=left) if left > 0 else None

    def good(file):
        try:
            # -l: it's an authority's, -L and -R: ask nobody online
            answer = ask("verify-cert", "-l", "-L", "-R", "offline", "-p", "ssl", "-c", str(file))
        except (OSError, subprocess.SubprocessError):
            return False
        return answer is not None and answer.returncode == 0

    found = PEM.findall(ask("find-certificate", "-a", "-p").stdout)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(8) as several:
        files = {}
        for pem in filter(_signs_itself, dict.fromkeys(found)):
            file = Path(tmp, f"{len(files)}.pem")
            file.write_bytes(pem)
            files[file] = pem
        return [pem for pem, yes in zip(files.values(), several.map(good, files), strict=True) if yes]


def system_certificates():
    """What this system trusts for websites, as X509. Whatever goes wrong, the proxy starts with certifi's list."""
    read = {"win32": _windows, "darwin": _mac}.get(sys.platform, _linux)
    found = []
    problem.clear()
    try:
        for data in read():
            kind = crypto.FILETYPE_PEM if data.startswith(b"-----") else crypto.FILETYPE_ASN1
            try:
                found.append(crypto.load_certificate(kind, data))
            except crypto.Error:  # one broken certificate must not cost the others
                pass
    except Exception as error:
        problem.append(type(error).__name__)  # for the log, which core/discord_reached.py writes
    return found


class DiscordTls(TlsConfig):
    """Certificates are always checked: against certifi's list, which mitmproxy uses, and the system's."""

    name = "tlsconfig"

    def __init__(self):
        self.ready = None  # the context that has the system's certificates

    def tls_start_server(self, tls_start):
        super().tls_start_server(tls_start)
        connection = tls_start.ssl_conn
        SSL._openssl_assert(SSL._lib.SSL_set1_curves_list(connection._ssl, KEY_GROUPS) == 1)
        context = connection.get_context()
        if context is not self.ready:  # mitmproxy keeps one for all connections
            store = context.get_cert_store()
            for certificate in trusted:
                store.add_cert(certificate)
            # as Discord does it: a company can list only the authority below its main one
            store.set_flags(crypto.X509StoreFlags.PARTIAL_CHAIN)
            self.ready = context


_kept = {}  # one group only -> context


def _python_context(one_group=True):
    """For the updater and the plugins' own requests. Python can only be told a single key group, see _connect()."""
    context = _kept.get(one_group)
    if context and context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED:  # nobody changed it
        return context
    context = ssl.create_default_context()
    if one_group:
        # truststore's has the real one inside
        getattr(context, "_ctx", context).set_ecdh_curve("X25519")
        context.one_group = True
    if sys.platform == "win32":  # Windows itself checks (windows/proxy_main.py), one request at a time per context
        return context
    if trusted:
        der = b"".join(crypto.dump_certificate(crypto.FILETYPE_ASN1, x) for x in trusted)
        context.load_verify_locations(cadata=der)
    # Python also wants details that certificates of antivirus programs often lack. Discord and browsers don't.
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    _kept[one_group] = context
    return context


def _open(address, timeout=None, source_address=None, **more):
    """socket.create_connection waits the whole timeout for an IPv6 that doesn't answer. Here IPv4 gets its turn soon."""
    first = {}
    if source_address is None:
        for family, _, _, _, to in socket.getaddrinfo(*address, type=socket.SOCK_STREAM):
            first.setdefault(family, to)
    known = timeout is None or isinstance(timeout, int | float)  # else it's Python's mark for "the default"
    for family, to in first.items() if len(first) > 1 else ():
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
        except OSError:  # IPv6 is switched off
            continue
        try:
            s.settimeout(min(timeout, FIRST_TRY) if known and timeout else FIRST_TRY)
            s.connect(to)
            s.settimeout(timeout if known else socket.getdefaulttimeout())
            return s
        except OSError:
            s.close()
    return socket.create_connection(address, timeout, source_address, **more)


_plain_connect = http.client.HTTPSConnection.connect


def _connect(self):
    """A server that doesn't have the one key group is asked again with all that Python has. Nothing was sent yet."""
    if self._create_connection is socket.create_connection:
        self._create_connection = _open
    try:
        _plain_connect(self)
    except ssl.SSLCertVerificationError:
        raise
    except ssl.SSLError:
        if not getattr(self._context, "one_group", False):
            raise
        self.sock.close()  # not self.close(): that forgets the request
        self._context = _python_context(one_group=False)
        _plain_connect(self)


def prepare():
    trusted[:] = system_certificates()
    _kept.clear()
    ssl._create_default_https_context = _python_context
    http.client.HTTPSConnection.connect = _connect


def use_every_address(loop):
    """With an IPv6 that doesn't work, IPv4 would only get its turn after two minutes."""
    loop.create_connection = functools.partial(loop.create_connection, happy_eyeballs_delay=SECOND_ADDRESS)
