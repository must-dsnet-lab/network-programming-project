"""Issue TLS certificates for a room hosted by the Android player app."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def _certificate_usage(*, ca: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not ca, content_commitment=False, key_encipherment=not ca,
        data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
        encipher_only=False, decipher_only=False,
    )


def ensure_android_room_certificate(store_dir: Path, host: str) -> Path:
    """Create one room's trust root and its IP-bound TLS certificate."""
    address = IPv4Address(host)
    if address.is_unspecified or address.is_multicast or address.is_reserved or address.is_link_local:
        raise ValueError("请选择有效的本机 IPv4 地址。")

    now = datetime.now(UTC)
    not_before = now - timedelta(minutes=10)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Rover Android Room CA")])
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_public_key = ca_key.public_key()
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(now + timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_certificate_usage(ca=True), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_public_key), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Rover Android Room")])
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_public_key = server_key.public_key()
    server = (
        x509.CertificateBuilder()
        .subject_name(server_name)
        .issuer_name(ca_name)
        .public_key(server_public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_certificate_usage(ca=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(server_public_key), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_public_key), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    # The room's signing key stays in memory. Publish the complete TLS files together.
    store = store_dir.resolve()
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".room-tls-", dir=store) as scratch:
        draft = Path(scratch) / "tls"
        draft.mkdir(mode=0o700)
        (draft / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        (draft / "server.pem").write_bytes(server.public_bytes(serialization.Encoding.PEM))
        private_key = draft / "server.key"
        private_key.touch(mode=0o600, exist_ok=False)
        private_key.write_bytes(server_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
        return draft.rename(store / f"room-{token_hex(8)}")
