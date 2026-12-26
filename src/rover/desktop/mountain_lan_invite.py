"""Portable Tianmen room invitations with the guest seat credential and public CA."""

import json
import re
import ssl
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from pathlib import Path
from ssl import PEM_cert_to_DER_cert

from rover.core.mountain_traffic import TruckId
from rover.desktop.mountain_lan_client import DeliveryLanConfig
from rover.desktop.secure_connection import _verified_tls_socket
from rover.desktop.tianmen_account_client import _exchange, _refusal
from rover.protocol.expert_management_codec import decode_expert_management, encode_expert_management
from rover.protocol.tianmen_accounts import (
    TianmenAccountError, TianmenAccountProfile, TianmenLogin, is_seat_ticket_value,
)
from rover.transport.tcp_transport import iter_records, send_record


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
        if (not certificate.isascii() or not certificate.startswith("-----BEGIN CERTIFICATE-----")
                or not certificate.endswith("-----END CERTIFICATE-----")
                or certificate.count("-----") != 4 or len(certificate) > 8_192):
            raise ValueError("邀请中的公开 CA 证书无效。")
        try:
            if not PEM_cert_to_DER_cert(certificate):
                raise ValueError
        except ValueError as exc:
            raise ValueError("邀请中的公开 CA 证书无效。") from exc

    def connection_config(self) -> DeliveryLanConfig:
        return DeliveryLanConfig(self.host, self.base_port, self.seat, None, self.credential,
                                 ca_pem=self.ca_pem)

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


def resolve_invite_code(profile: TianmenAccountProfile, login: TianmenLogin, code: str) -> DeliveryRoomInvite:
    """Exchange a short code for a one-use grant, then fetch the invite from the guest TLS port."""
    match = re.fullmatch(
        r"(?:(?:天门山运输\s*·\s*)?邀请口令\s*[：:]?\s*)?([0-9]{3})[ ]?([0-9]{3})",
        code.strip() if isinstance(code, str) and len(code) <= 100 else "",
    )
    if not match:
        raise TianmenAccountError("请输入六位数字邀请口令。")
    reply = _exchange(profile, "resolve_tianmen_invite", login_token=login.token, code="".join(match.groups()))
    if reply.get("ok") is not True:
        raise _refusal(reply)
    try:
        endpoint = TianmenAccountProfile(reply["host"], reply["base_port"], reply["ca_pem"])
        grant, seat = reply["grant"], reply["seat"]
        if seat not in ("A", "B") or not 1024 <= endpoint.port <= 65532 or not is_seat_ticket_value(grant):
            raise ValueError
        address = (endpoint.host, endpoint.port + (seat == "B"))
        with _verified_tls_socket(address, None, endpoint.host, 3.0, ca_pem=endpoint.ca_pem) as tls:
            send_record(tls, encode_expert_management("redeem_tianmen_invite", 1, grant=grant))
            result = decode_expert_management(next(iter_records(tls, record_timeout_s=3.0), b""))
        if (result["type"] != "tianmen_invite_result" or result["request_id"] != 1
                or result.get("ok") is not True):
            raise ValueError
        return DeliveryRoomInvite(endpoint.host, endpoint.port, seat, result["credential"], endpoint.ca_pem)
    except TianmenAccountError:
        raise
    except ssl.SSLError as exc:
        raise TianmenAccountError("房间证书校验失败，请核对邀请。") from exc
    except OSError as exc:
        raise TianmenAccountError("无法连接房主，请检查局域网和房间状态。") from exc
    except (ValueError, KeyError) as exc:
        raise TianmenAccountError("没有取得有效邀请，请让房主刷新口令。") from exc
