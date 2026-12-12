"""运行环境探测：平台标识、局域网地址、是否手机端。

手机端是「独立 App」形态，Python 和界面都跑在同一台设备上，所以这里只做
**展示与诊断**，不承担鉴权、配对或地址协商。默认仍然只监听回环地址，
把地址列出来只是为了让人知道「如果真要给平板用，该连哪里」。
"""

from __future__ import annotations

import os
import socket
import sys
from typing import Any

# 这些网卡基本是虚拟的（容器、虚拟机、VPN），列出来只会让人困惑
_VIRTUAL_PREFIXES = (
    "docker",
    "br-",
    "veth",
    "virbr",
    "vmnet",
    "utun",
    "tun",
    "tap",
    "zt",
    "tailscale",
    "wg",
    "ham",
    "llw",
    "awdl",
    "bridge",
)


def is_android() -> bool:
    """Chaquopy 里 `sys.platform` 仍然是 linux，只能靠环境变量认。"""
    if os.getenv("MUSICDOCK_ANDROID") == "1":
        return True
    return "ANDROID_ARGUMENT" in os.environ or "ANDROID_DATA" in os.environ


def platform_label() -> str:
    if is_android():
        return "android"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform or "unknown"


def _is_private_ipv4(host: str) -> bool:
    parts = host.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(octet < 0 or octet > 255 for octet in octets):
        return False
    first, second = octets[0], octets[1]
    if first == 10:
        return True
    if first == 172 and 16 <= second <= 31:
        return True
    if first == 192 and second == 168:
        return True
    return False


def _iface_name_for(host: str) -> str:
    """尽力找出这个地址对应的网卡名；找不到就返回空串（不影响使用）。"""
    try:
        import psutil  # type: ignore - 可选依赖
    except Exception:
        return ""
    try:
        for name, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if str(getattr(addr, "address", "")) == host:
                    return name
    except Exception:
        return ""
    return ""


def local_addresses() -> list[str]:
    """本机私网 IPv4，按「像真实网卡」的程度排序。

    走 `getaddrinfo(hostname)` 而不是只靠 UDP 探路：一台机器常常同时连着
    Wi-Fi 和有线，只探一个会漏。探到的地址还要过一遍网卡名过滤。
    """
    found: dict[str, str] = {}

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            address = str(info[4][0])
            if _is_private_ipv4(address):
                found.setdefault(address, "")
    except OSError:
        pass

    # UDP connect 不真的发包，只是让内核挑一条出口路由
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 80))  # TEST-NET-1，不会真的连出去
        address = probe.getsockname()[0]
        if _is_private_ipv4(address):
            found.setdefault(address, "")
    except OSError:
        pass
    finally:
        probe.close()

    for address in list(found):
        found[address] = _iface_name_for(address)

    def score(address: str) -> tuple[int, str]:
        name = found.get(address, "").lower()
        virtual = 1 if any(name.startswith(prefix) for prefix in _VIRTUAL_PREFIXES) else 0
        return (virtual, address)

    return sorted(found, key=score)


def network_info(host: str = "127.0.0.1", port: int = 8765) -> dict[str, Any]:
    """给前端「我的」页用的环境信息。"""
    loopback = host in {"127.0.0.1", "localhost", "::1"}
    addresses = local_addresses()
    return {
        "platform": platform_label(),
        "android": is_android(),
        "loopback_only": loopback,
        "host": host,
        "port": port,
        "url": f"http://{'127.0.0.1' if loopback else host}:{port}",
        "addresses": addresses,
        "lan_urls": [f"http://{address}:{port}" for address in addresses],
        # 只监听回环时，其它设备连不上是设计如此，不是故障
        "note": (
            "只监听本机，其它设备无法访问。"
            if loopback
            else "已在局域网监听；本项目没有鉴权，请勿暴露到公网。"
        ),
    }
