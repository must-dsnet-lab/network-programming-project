"""List local IPv4 addresses for Qt host setup screens."""

from dataclasses import dataclass
from ipaddress import IPv4Address

from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface


@dataclass(frozen=True)
class LocalIPv4:
    name: str
    address: IPv4Address
    physical: bool


def local_ipv4_addresses() -> list[LocalIPv4]:
    flags = QNetworkInterface.InterfaceFlag
    types = QNetworkInterface.InterfaceType
    active = flags.IsUp | flags.IsRunning
    virtual_names = ("virtual", "虚拟", "vmware", "vmnet", "vbox", "vethernet", "vpn", "tailscale", "zerotier", "wireguard")
    candidates = []
    for interface in QNetworkInterface.allInterfaces():
        state = interface.flags()
        if state & active != active or state & flags.IsLoopBack:
            continue
        name = interface.humanReadableName()
        normalized_name = name.casefold()
        physical = (
            interface.type() in (types.Wifi, types.Ethernet)
            and not any(marker in normalized_name for marker in virtual_names)
        )
        for entry in interface.addressEntries():
            address = entry.ip()
            if address.protocol() != QAbstractSocket.NetworkLayerProtocol.IPv4Protocol:
                continue
            ipv4 = IPv4Address(address.toString())
            if ipv4.is_loopback or ipv4.is_unspecified or ipv4.is_multicast or ipv4.is_reserved:
                continue
            candidates.append(LocalIPv4(name, ipv4, physical))
    return sorted(candidates, key=lambda entry: (
        entry.address.is_link_local, not entry.physical, entry.name, str(entry.address),
    ))
