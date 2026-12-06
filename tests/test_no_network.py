import httpx
import pytest

from conftest import NetworkBlockedError


def test_real_network_request_is_blocked():
    with pytest.raises((NetworkBlockedError, httpx.ConnectError)):
        httpx.get("https://www.twse.com.tw/", timeout=2)
