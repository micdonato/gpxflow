from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from gpxflow import overpass
from gpxflow.config import Config

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must run offline: any real socket connection fails loudly."""

    def guard(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access attempted in tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    overpass.forget_networks()  # each test brings its own fixtures


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(cache_dir=tmp_path / "cache", cache_ttl=0, contact="https://example.org/test")


def load_fixture(trail: str, name: str) -> dict:
    return json.loads((FIXTURES / trail / name).read_text())
