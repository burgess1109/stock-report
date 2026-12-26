"""測試共用設定：禁止任何真實網路連線。"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class NetworkBlockedError(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """不讓開發者本機的 FINMIND_TOKEN，或專案根目錄的 .env、screen.toml 影響測試。"""
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def guard(*args, **kwargs):
        raise NetworkBlockedError("測試不得連網")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket.socket, "connect_ex", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket, "getaddrinfo", guard)
