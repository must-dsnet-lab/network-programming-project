"""Local history of operator-provided public profiles shared by desktop and Android."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile


_MAX_SERVERS = 10
_MAX_BYTES = _MAX_SERVERS * 16_384


class _InvalidHistory(TianmenAccountError):
    """A fresh import can repair invalid data, but must never mask an I/O failure."""


class TianmenProfileStore:
    def __init__(self, directory: Path) -> None:
        self._path = directory / "tianmen-servers.json"

    def entries(self) -> list[TianmenAccountProfile]:
        """Return recent servers in selection order, revalidating every public CA."""
        try:
            with self._path.open("rb") as stream:
                raw = stream.read(_MAX_BYTES + 1)
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise TianmenAccountError("无法读取本机服务器列表，请检查应用存储权限。") from exc

        try:
            if len(raw) > _MAX_BYTES:
                raise ValueError
            data = json.loads(raw.decode("utf-8"))
            if (not isinstance(data, dict) or data.keys() != {"version", "servers"}
                    or type(data["version"]) is not int or data["version"] != 1
                    or not isinstance(data["servers"], list) or len(data["servers"]) > _MAX_SERVERS):
                raise ValueError
            valid = {}
            for item in data["servers"]:
                if not isinstance(item, dict) or item.keys() != {"host", "port", "ca_pem"}:
                    continue
                try:
                    profile = TianmenAccountProfile(**item)
                except (TianmenAccountError, TypeError):  # OpenSSL rejects non-ASCII PEM data.
                    continue
                valid.setdefault((profile.host, profile.port), profile)
            if data["servers"] and not valid:
                raise ValueError
            return list(valid.values())
        except (ValueError, RecursionError) as exc:
            raise _InvalidHistory("本机服务器列表损坏，请重新导入账号配置。") from exc

    def remember(self, profile: TianmenAccountProfile) -> None:
        """Promote a selected server or replace its trust anchor on explicit import."""
        try:
            previous = self.entries()
        except _InvalidHistory:
            previous = []
        if previous and previous[0] == profile:
            return
        others = [p for p in previous if (p.host, p.port) != (profile.host, profile.port)]
        servers = [{"host": p.host, "port": p.port, "ca_pem": p.ca_pem}
                   for p in [profile, *others][:_MAX_SERVERS]]
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=self._path.parent, delete=False)
            pending = Path(temporary.name)
            try:
                with temporary:
                    json.dump({"version": 1, "servers": servers}, temporary)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                pending.replace(self._path)
            finally:
                pending.unlink(missing_ok=True)
        except OSError as exc:
            raise TianmenAccountError("无法保存服务器配置，请检查本机空间和应用存储权限。") from exc
