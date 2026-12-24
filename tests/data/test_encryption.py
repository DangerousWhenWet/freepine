"""ADR-0053: encrypted connections to PostgreSQL and MySQL, with small fake servers.

Each server speaks only the start of its protocol. When the client accepts the connection
and signs in, the server answers with the error "signed in"."""

import contextlib
import datetime
import socket
import ssl
import struct
import threading
from contextlib import contextmanager

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from freepine.data import sql_source, tls, trust
from freepine.data.csv_source import SourceUnavailable
from freepine.document.model import LabelDocument, Media, SqlSource
from freepine.document.serialize import from_json, to_json

DRIVERS = ("postgresql", "mysql")


def certificate(folder, name: str, file: str):
    """A certificate for this server name, signed by itself: (certificate, key)."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    crt, pkey = folder / f"{file}.crt", folder / f"{file}.key"
    crt.write_bytes(made.public_bytes(pem))
    pkey.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return crt, pkey


@pytest.fixture(scope="module")
def certificates(tmp_path_factory):
    folder = tmp_path_factory.mktemp("certificates")
    return {
        "right": certificate(folder, "localhost", "right"),
        "wrong name": certificate(folder, "other.example", "wrong"),
        "unknown": certificate(folder, "localhost", "unknown"),
    }


def postgresql(client, context, log) -> None:
    size, code = struct.unpack("!II", client.recv(8))
    if code == 80877103:  # SSLRequest
        client.sendall(b"S" if context else b"N")
        if context:
            client = context.wrap_socket(client, server_side=True)
        first = client.recv(4)
        if not first:
            return  # the client refused to go on without TLS
        size = struct.unpack("!I", first)[0]
        client.recv(size - 4)
    else:
        client.recv(size - 8)
    log.append("encrypted" if isinstance(client, ssl.SSLSocket) else "plain")
    fields = b"SFATAL\0VFATAL\0C28000\0Msigned in\0\0"
    client.sendall(b"E" + struct.pack("!I", len(fields) + 4) + fields)
    client.recv(1)


def mysql(client, context, log) -> None:
    def packet(number: int, body: bytes) -> bytes:
        return struct.pack("<I", len(body))[:3] + bytes([number]) + body

    flags = 0x00000001 | 0x00000200 | 0x00008000 | 0x00080000 | (0x00000800 if context else 0)
    greeting = b"\x0a8.0.0\0" + struct.pack("<I", 1) + b"12345678\0"
    greeting += struct.pack("<HBHHB", flags & 0xFFFF, 45, 2, flags >> 16, 21) + bytes(10)
    client.sendall(packet(0, greeting + b"123456789012\0mysql_native_password\0"))
    head = client.recv(4)
    if not head:
        return
    body = client.recv(int.from_bytes(head[:3], "little"))
    if len(body) == 32:  # the request for TLS
        client = context.wrap_socket(client, server_side=True)
        head = client.recv(4)
        client.recv(int.from_bytes(head[:3], "little"))
    log.append("encrypted" if isinstance(client, ssl.SSLSocket) else "plain")
    client.sendall(packet(head[3] + 1, b"\xff\x15\x04#28000signed in"))


@contextmanager
def server(driver: str, files=None):
    """A server on this computer: (its port, how each client signed in)."""
    context = None
    if files is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*files)
    log: list[str] = []
    done = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        while True:
            client, _ = listener.accept()
            if done.is_set():
                client.close()
                return
            client.settimeout(5)
            # An error: the client refused the certificate.
            with client, contextlib.suppress(OSError, struct.error):
                {"postgresql": postgresql, "mysql": mysql}[driver](client, context, log)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1], log
    finally:
        done.set()
        socket.create_connection(listener.getsockname()).close()  # ends the accept
        thread.join(10)
        listener.close()


def source(driver: str, encryption, port: int = 5432) -> SqlSource:
    return SqlSource(
        id="s",
        name="Stock",
        driver=driver,
        host="localhost",
        port=port,
        database="stock",
        user="labels",
        query="SELECT 1",
        encryption=encryption,
    )


def message(driver: str, encryption, port: int) -> str:
    with pytest.raises(SourceUnavailable) as error:
        sql_source.SERVER_READERS[driver](source(driver, encryption, port), "secret")
    return str(error.value)


@pytest.fixture
def trusted(monkeypatch, certificates):
    """This computer trusts the "right" and the "wrong name" certificates."""
    folder = certificates["right"][0].parent
    file = folder / "trusted.pem"
    file.write_bytes(
        certificates["right"][0].read_bytes() + certificates["wrong name"][0].read_bytes()
    )

    @contextmanager
    def fake():
        yield str(file)

    monkeypatch.setattr(tls, "trusted_certificates", fake)


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize(
    ("encryption", "expected"),
    [("off", "plain"), (None, "plain"), ("required", None), ("verified", None)],
)
def test_a_server_without_tls(driver, encryption, expected, trusted):
    with server(driver) as (port, log):
        text = message(driver, encryption, port)
    assert ("signed in" in text) == (expected is not None)
    assert set(log) == ({expected} if expected else set())


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize(
    ("encryption", "files", "expected"),
    [
        ("off", "right", "plain"),
        (None, "unknown", "encrypted"),
        ("required", "unknown", "encrypted"),
        ("required", "wrong name", "encrypted"),
        ("verified", "right", "encrypted"),
        ("verified", "unknown", None),
        ("verified", "wrong name", None),
    ],
)
def test_a_server_with_tls(driver, encryption, files, expected, trusted, certificates):
    with server(driver, certificates[files]) as (port, log):
        text = message(driver, encryption, port)
    assert ("signed in" in text) == (expected is not None), text
    # Without a setting, libpq signs in with TLS first, and tries again without it after
    # an error.
    assert log[:1] == ([expected] if expected else [])
    if encryption is not None:
        assert set(log) <= {expected}


def test_the_certificates_of_this_computer():
    with tls.trusted_certificates() as file:
        assert tls.context(True, file).cert_store_stats()["x509_ca"] > 10


def test_no_certificates_is_a_problem(monkeypatch):
    def none():
        raise OSError("this computer has no trusted certificates")

    monkeypatch.setattr(tls, "trusted_certificates", none)
    assert "no trusted certificates" in message("postgresql", "verified", 1)


def test_the_setting_in_the_file_and_in_the_trust():
    def key(encryption):
        return trust.key(source("mysql", encryption), None)

    assert len({key(e) for e in (None, "off", "required", "verified")}) == 4
    for encryption in (None, "verified"):
        document = LabelDocument(
            media=Media(width=50, height=30), sources=[source("mysql", encryption)]
        )
        text = to_json(document)
        assert ('"encryption"' in text) == (encryption is not None)
        assert from_json(text).sources[0].encryption == encryption
    with pytest.raises(ValueError, match="only a PostgreSQL or MySQL source"):
        source("odbc", "required")


@pytest.mark.parametrize("encryption", list(tls.NAMES))
def test_the_question_shows_the_setting(encryption):
    shown = sql_source.details(source("postgresql", encryption), None)
    assert shown == [f"Encryption: {tls.NAMES[encryption]}"]
    assert sql_source.details(source("odbc", None), None) == []
