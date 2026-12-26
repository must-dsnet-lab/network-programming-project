"""Use the operator's verified account endpoint for registration and room identity."""

import ssl
from time import monotonic

from rover.desktop.secure_connection import _verified_tls_socket
from rover.protocol.expert_management_codec import decode_expert_management, encode_expert_management
from rover.protocol.tianmen_accounts import (
    LOGIN_LIFETIME_S,
    TianmenAccountError,
    TianmenAccountProfile,
    TianmenLogin,
    TianmenLoginExpired,
    is_seat_ticket_value,
)
from rover.transport.tcp_transport import iter_records, send_record


_ERRORS = {
    "invite_invalid": "邀请口令无效、已过期或房间已有队友。请向房主索取新口令。",
    "invite_unavailable": "房间已关闭或已有队友，无法生成邀请口令。",
    "invite_rate_limited": "口令尝试过于频繁，请稍后再试。",
    "invalid_account": "用户名不符合要求。请使用字母或数字开头，最多 64 个字符，可含点、横线和下划线。",
    "invalid_credential": "密码不符合要求。请填写至少 12 个字符的密码。",
    "account_exists": "这个用户名已经注册。请直接登录或更换用户名。",
    "invalid_login": "用户名或密码不正确。",
    "service_busy": "账号服务暂时繁忙，请稍后重试。",
    "database_unavailable": "账号数据库暂不可用，请联系部署人员。",
    "invalid_request": "账号服务拒绝了请求。请核对两端版本和房间邀请。",
    "room_conflict": "开发端已有不同配置的房间记录，请重新创建房间。",
    "invalid_publisher": "开发端未接受这次房间上报，请核对房主的房间记录。",
    "event_conflict": "本次上报与开发端已收到的房间事件不一致。",
    "event_out_of_order": "开发端正在等待前一条房间事件，请稍后重试。",
    "room_closed": "开发端已关闭这局的记录。",
    "invalid_room_member": "开发端无法确认这名驾驶员的账号和座位。",
    "invalid_room_transition": "开发端当前记录的房间状态无法执行这个操作。",
    "history_item_too_large": "有一条联机记录超出传输大小。请在开发端数据库查看。",
}


class AccountUnreachable(TianmenAccountError):
    """Transport outage only. Authentication and TLS failures never qualify."""


def _exchange(profile: TianmenAccountProfile, operation: str, **fields: object) -> dict[str, object]:
    try:
        request = encode_expert_management(operation, 1, **fields)
        with _verified_tls_socket(
            (profile.host, profile.port), None, profile.host, 3.0, ca_pem=profile.ca_pem,
        ) as tls:
            send_record(tls, request)
            record = next(iter_records(tls, record_timeout_s=2.0), None)
        if record is None:
            raise ValueError("account service ended before replying")
        reply = decode_expert_management(record)
        if (
            reply.pop("type") != "tianmen_account_result"
            or reply.pop("request_id") != 1
            or type(reply.get("ok")) is not bool
        ):
            raise ValueError("invalid account reply envelope")
        del reply["version"]
        return reply
    except ssl.SSLError as exc:
        raise TianmenAccountError("账号服务的 TLS 证书校验或握手失败，请核对部署人员给出的配置。") from exc
    except OSError as exc:
        raise AccountUnreachable("无法连接账号服务。请检查服务器是否启动以及局域网是否连通。") from exc
    except ValueError as exc:
        raise TianmenAccountError("账号请求或服务响应无法读取，请核对两端软件版本。") from exc


def _refusal(reply: dict[str, object]) -> TianmenAccountError:
    reason = reply.get("reason")
    if reply.get("ok") is False and reason == "login_expired":
        return TianmenLoginExpired("登录已失效，请重新登录后继续。")
    if reply.get("ok") is False and isinstance(reason, str) and reason in _ERRORS:
        return TianmenAccountError(_ERRORS[reason])
    return TianmenAccountError("账号服务返回了无法识别的结果。")


def probe_tianmen_account(profile: TianmenAccountProfile) -> None:
    """Check the configured TLS identity and protocol without sending login details."""
    reply = _exchange(profile, "probe_tianmen_account")
    if reply == {"ok": False, "reason": "invalid_request"}:
        raise TianmenAccountError("服务未支持检测，请更新账号服务后使用口令。仍可登录后手动输入或导入邀请文件。")
    if reply != {"ok": True}:
        raise _refusal(reply)


def register_tianmen_account(profile: TianmenAccountProfile, username: str, password: str) -> None:
    reply = _exchange(profile, "register_tianmen_account", username=username, password=password)
    if reply != {"ok": True}:
        raise _refusal(reply)


def login_tianmen_account(profile: TianmenAccountProfile, username: str, password: str) -> TianmenLogin:
    deadline = monotonic() + LOGIN_LIFETIME_S
    reply = _exchange(profile, "login_tianmen_account", username=username, password=password)
    token = reply.get("token")
    if reply.get("ok") is not True or reply.get("username") != username or not is_seat_ticket_value(token):
        raise _refusal(reply)
    return TianmenLogin(username, token, deadline)


def issue_seat_ticket(profile: TianmenAccountProfile, username: str, password: str, scope: str) -> str:
    return _request_seat_ticket(profile, scope, username=username, password=password)


def issue_login_seat_ticket(profile: TianmenAccountProfile, login: TianmenLogin, scope: str) -> str:
    return _request_seat_ticket(profile, scope, token=login.token)


def _request_seat_ticket(profile: TianmenAccountProfile, scope: str, **credentials: str) -> str:
    reply = _exchange(profile, "issue_seat_ticket", scope=scope, **credentials)
    ticket = reply.get("ticket")
    if reply.get("ok") is not True or not is_seat_ticket_value(ticket):
        raise _refusal(reply)
    return ticket


def redeem_seat_ticket(profile: TianmenAccountProfile, ticket: str, scope: str) -> str | None:
    reply = _exchange(profile, "redeem_seat_ticket", ticket=ticket, scope=scope)
    if reply == {"ok": False, "reason": "invalid_ticket"}:
        return None
    username = reply.get("username")
    if reply.get("ok") is not True or not isinstance(username, str) or not username:
        raise _refusal(reply)
    return username
