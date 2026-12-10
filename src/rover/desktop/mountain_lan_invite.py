"""Portable Tianmen room invitations with the guest seat credential and public CA."""

import json
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from pathlib import Path
from ssl import PEM_cert_to_DER_cert

from rover.core.mountain_traffic import TruckId
from rover.desktop.mountain_lan_client import DeliveryLanConfig


_MAX_INVITE_BYTES = 16_384


@dataclass(frozen=True)
class DeliveryRoomInvite:
    host: str
    base_port: int
    seat: TruckId
    credential: str = field(repr=False)
    ca_pem: str = field(repr=False)

    def __post_init__(self) -> None:
        try:
            address = IPv4Address(self.host) if isinstance(self.host, str) else None
        except ValueError as exc:
            raise ValueError("邀请中的房主 IPv4 无效。请让房主重新发送邀请。") from exc
        if (address is None or address.is_unspecified or address.is_multicast
                or address.is_reserved or address.is_link_local):
            raise ValueError("邀请中的房主 IPv4 无效。请让房主重新发送邀请。")
        if type(self.base_port) is not int or not 1024 <= self.base_port <= 65532:
            raise ValueError("邀请中的房间基准端口无效。")
        if self.seat not in ("A", "B"):
            raise ValueError("邀请中的驾驶座位无效。")
        if not isinstance(self.credential, str) or not 1 <= len(self.credential) <= 256 or not self.credential.strip():
            raise ValueError("邀请中的座位凭据无效。")
        certificate = self.ca_pem.strip() if isinstance(self.ca_pem, str) else ""
        if (not certificate.startswith("-----BEGIN CERTIFICATE-----")
                or not certificate.endswith("-----END CERTIFICATE-----")
                or certificate.count("-----") != 4 or len(certificate) > 8_192):
            raise ValueError("邀请中的公开 CA 证书无效。")
        try:
            if not PEM_cert_to_DER_cert(certificate):
                raise ValueError
        except ValueError as exc:
            raise ValueError("邀请中的公开 CA 证书无效。") from exc

    def connection_config(self, *, reset_fault: bool = False) -> DeliveryLanConfig:
        return DeliveryLanConfig(self.host, self.base_port, self.seat, None, self.credential,
                                 reset_fault=reset_fault, ca_pem=self.ca_pem)

    def save(self, path: Path) -> None:
        payload = {
            "version": 1, "host": self.host, "base_port": self.base_port, "seat": self.seat,
            "credential": self.credential, "ca_pem": self.ca_pem,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "DeliveryRoomInvite":
        with path.open("rb") as invitation:
            data = invitation.read(_MAX_INVITE_BYTES + 1)
        if len(data) > _MAX_INVITE_BYTES:
            raise ValueError("邀请文件过大。请选择房主导出的邀请文件。")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise ValueError("无法读取邀请文件。请选择房主导出的 .rover-room 文件。") from exc
        if (not isinstance(payload, dict) or type(payload.get("version")) is not int
                or payload["version"] != 1):
            raise ValueError("邀请文件版本不受支持。请确认两台电脑使用同一版本。")
        try:
            return cls(payload["host"], payload["base_port"], payload["seat"], payload["credential"], payload["ca_pem"])
        except KeyError as exc:
            raise ValueError("邀请文件缺少连接信息。请让房主重新导出。") from exc
