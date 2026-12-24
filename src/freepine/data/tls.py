"""Encrypted database connections (ADR-0053)."""

from __future__ import annotations

import contextlib
import os
import ssl
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

NAMES = {
    "off": "Off",
    None: "When the server offers it",
    "required": "Required, any certificate",
    "verified": "Required, trusted certificate",
}
SERVER_AUTHENTICATION = "1.3.6.1.5.5.7.3.1"
# The certificates that the system trusts, by distribution. The OpenSSL inside a package
# does not know where the system keeps them.
BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora, RHEL
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",  # Alpine, macOS
)


def _windows_roots() -> str:
    """The root certificates of Windows that can identify a server, as PEM text."""
    if sys.platform != "win32":
        return ""
    return "".join(
        ssl.DER_cert_to_PEM_cert(data)
        for data, encoding, trust in ssl.enum_certificates("ROOT")
        if encoding == "x509_asn" and (trust is True or SERVER_AUTHENTICATION in trust)
    )


@contextlib.contextmanager
def trusted_certificates() -> Iterator[str]:
    """A PEM file with the certificates that this computer trusts, while it is needed.
    Raises OSError when there are none."""
    if sys.platform != "win32":
        for name in (os.environ.get("SSL_CERT_FILE"), *BUNDLES):
            if name and os.path.isfile(name):
                yield name
                return
        raise OSError("this computer has no list of trusted certificates")
    text = _windows_roots()
    if not text:
        raise OSError("this computer has no trusted certificates")
    with tempfile.TemporaryDirectory(prefix="freepine-") as folder:
        file = Path(folder) / "roots.pem"
        file.write_text(text, encoding="ascii")
        yield str(file)


def context(verified: bool, certificates: str | None = None) -> ssl.SSLContext:
    """A TLS context that checks the certificate and the server name, or neither."""
    if not verified:
        found = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        found.check_hostname = False
        found.verify_mode = ssl.CERT_NONE
        return found
    found = ssl.create_default_context(cafile=certificates)
    # Many private certificate authorities do not mark their certificate as strictly as
    # Python 3.13 wants. Other programs accept them.
    found.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return found
