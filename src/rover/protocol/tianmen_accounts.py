"""Account service configuration and seat-ticket scope for Tianmen LAN rooms."""

from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
from string import hexdigits
import ssl
from typing import TypeGuard


DEFAULT_ACCOUNT_PORT = 19476
LOGIN_LIFETIME_S = 4 * 60 * 60
_MAX_PROFILE_BYTES = 16_384
_PROFILE_FIELDS = {"version", "host", "port", "ca_pem"}


class TianmenAccountError(ConnectionError):
    """An account configuration or operation error suitable for the user interface."""


class TianmenLoginExpired(TianmenAccountError):
    """The account service needs the player to sign in again."""


@dataclass(frozen=True)
class TianmenLogin:
    username: str
    token: str = field(repr=False)
    local_deadline: float = field(default=0.0, repr=False, compare=False)


@dataclass(frozen=True)
class TianmenAccountProfile:
    """The operator-provided account address and one public CA certificate."""

    host: str
    port: int
    ca_pem: str = field(repr=False)

    def __post_init__(self) -> None:
        try:
            if not isinstance(self.host, str):
                raise ValueError
            address = IPv4Address(self.host)
            if (
                address.is_unspecified
                or address.is_multicast
                or address.is_reserved
                or address.is_link_local
            ):
                raise ValueError
        except ValueError as exc:
            raise TianmenAccountError("账号配置需要有效的服务器 IPv4 地址。") from exc
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise TianmenAccountError("账号配置中的服务器端口无效。")
        certificate = self.ca_pem.strip() if isinstance(self.ca_pem, str) else ""
        if (
            len(certificate) > 8192 or not certificate.isascii()
            or not certificate.startswith("-----BEGIN CERTIFICATE-----")
            or not certificate.endswith("-----END CERTIFICATE-----")
            or certificate.count("-----") != 4
        ):
            raise TianmenAccountError("账号配置需要一张公开 CA 证书。")
        try:
            trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            trust.load_verify_locations(cadata=certificate)
            der = ssl.PEM_cert_to_DER_cert(certificate)
            if trust.get_ca_certs(binary_form=True) != [der]:
                raise ValueError
        except (ValueError, ssl.SSLError) as exc:
            raise TianmenAccountError("账号配置中的公开 CA 证书无效。") from exc
        object.__setattr__(self, "host", str(address))
        object.__setattr__(self, "ca_pem", ssl.DER_cert_to_PEM_cert(der))

    def to_json(self) -> str:
        data = {"version": 1, "host": self.host, "port": self.port, "ca_pem": self.ca_pem}
        return json.dumps(data, indent=2) + "\n"

    @classmethod
    def from_environment(cls) -> "TianmenAccountProfile | None":
        profile_path = os.environ.get("ROVER_TIANMEN_ACCOUNTS", "").strip()
        return cls.load(Path(profile_path)) if profile_path else None

    @classmethod
    def load(cls, profile_path: Path) -> "TianmenAccountProfile":
        try:
            with profile_path.open("rb") as stream:
                data = stream.read(_MAX_PROFILE_BYTES + 1)
            if len(data) > _MAX_PROFILE_BYTES:
                raise ValueError
            settings = json.loads(data.decode("utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            raise TianmenAccountError("无法读取账号配置。请选择开发端提供的 tianmen-accounts.json。") from exc
        if (
            not isinstance(settings, dict)
            or settings.keys() != _PROFILE_FIELDS
            or type(settings["version"]) is not int
            or settings["version"] != 1
        ):
            raise TianmenAccountError("账号配置格式或版本无效。请使用部署人员导出的配置文件。")
        return cls(settings["host"], settings["port"], settings["ca_pem"])


def seat_ticket_scope(seat: str, credential: str) -> str:
    """Derive the account ticket scope without sending the invite secret to the account server."""
    if seat not in ("A", "B") or not isinstance(credential, str) or not credential.strip():
        raise ValueError("a seat and its invite credential are required")
    identity = f"rover-tianmen-seat-v1\0{seat}\0{credential}".encode("utf-8")
    return sha256(identity).hexdigest()


def is_seat_ticket_value(value: object) -> TypeGuard[str]:
    """Check the 256-bit hex representation used for scopes, tickets and login tokens."""
    return isinstance(value, str) and len(value) == 64 and all(char in hexdigits for char in value)
