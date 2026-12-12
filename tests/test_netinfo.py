"""运行环境探测：平台判定、私网地址过滤、监听范围提示。"""

from musicdock import netinfo


def test_is_android_by_env(monkeypatch):
    monkeypatch.delenv("MUSICDOCK_ANDROID", raising=False)
    monkeypatch.delenv("ANDROID_ARGUMENT", raising=False)
    monkeypatch.delenv("ANDROID_DATA", raising=False)
    assert netinfo.is_android() is False

    monkeypatch.setenv("MUSICDOCK_ANDROID", "1")
    assert netinfo.is_android() is True


def test_private_ipv4_filter():
    assert netinfo._is_private_ipv4("192.168.1.23")
    assert netinfo._is_private_ipv4("10.0.0.5")
    assert netinfo._is_private_ipv4("172.16.3.4")
    assert netinfo._is_private_ipv4("172.31.255.254")

    # 公网、回环、广播都不该被当成局域网地址
    assert not netinfo._is_private_ipv4("8.8.8.8")
    assert not netinfo._is_private_ipv4("127.0.0.1")
    assert not netinfo._is_private_ipv4("172.32.0.1")
    assert not netinfo._is_private_ipv4("255.255.255.255")
    assert not netinfo._is_private_ipv4("not-an-ip")


def test_network_info_loopback_default(monkeypatch):
    monkeypatch.setattr(netinfo, "local_addresses", lambda: ["192.168.1.23"])
    info = netinfo.network_info("127.0.0.1", 8765)

    assert info["loopback_only"] is True
    assert info["url"] == "http://127.0.0.1:8765"
    assert info["lan_urls"] == ["http://192.168.1.23:8765"]
    assert "其它设备无法访问" in info["note"]


def test_network_info_lan_warns_about_exposure(monkeypatch):
    monkeypatch.setattr(netinfo, "local_addresses", lambda: [])
    info = netinfo.network_info("0.0.0.0", 9000)

    assert info["loopback_only"] is False
    assert info["url"] == "http://0.0.0.0:9000"
    assert "请勿暴露到公网" in info["note"]


def test_local_addresses_are_private():
    for address in netinfo.local_addresses():
        assert netinfo._is_private_ipv4(address)
