from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from trail2gpx.cache import DiskCache
from trail2gpx.config import Config, load_config
from trail2gpx.geo import elevation_gain, hausdorff, haversine, path_length, point_along
from trail2gpx.http import HttpClient, ServiceError


def test_config_layers(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('brouter_url = "http://homelab:17777/brouter"\ncache_ttl = 60\n')
    cfg = load_config(cfg_file, env={"TRAIL2GPX_CACHE_TTL": "5"})
    assert cfg.brouter_url == "http://homelab:17777/brouter"
    assert cfg.cache_ttl == 5  # env wins over file
    assert cfg.overpass_url == Config().overpass_url


def test_config_rejects_unknown_keys(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text("brouter = 'x'\n")
    with pytest.raises(ValueError, match="unknown config keys"):
        load_config(cfg_file, env={})


def test_cache_roundtrip_and_ttl(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path, ttl=100)
    key = DiskCache.key("POST", "https://x", "data=1")
    assert cache.get(key) is None
    cache.set(key, b"hello")
    assert cache.get(key) == b"hello"
    assert DiskCache(tmp_path, ttl=0).get(key) is None


def test_http_retries_on_429_and_sends_user_agent(config: Config) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, content=b"ok")

    sleeps: list[float] = []
    client = HttpClient(config, transport=httpx.MockTransport(handler), sleep=sleeps.append)
    assert client.get("https://api.example/x") == b"ok"
    assert len(calls) == 2
    assert 3.0 in sleeps
    assert calls[0].headers["User-Agent"].startswith("trail2gpx/")
    assert "https://example.org/test" in calls[0].headers["User-Agent"]


def test_http_raises_on_4xx(config: Config) -> None:
    client = HttpClient(
        config, transport=httpx.MockTransport(lambda r: httpx.Response(400, text="bad query"))
    )
    with pytest.raises(ServiceError, match="bad query"):
        client.get("https://api.example/x")


def test_http_uses_cache(tmp_path: Path) -> None:
    cfg = Config(cache_dir=tmp_path, cache_ttl=3600)
    n = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        return httpx.Response(200, content=b"body")

    client = HttpClient(cfg, transport=httpx.MockTransport(handler), sleep=lambda s: None)
    client.post("https://api.example/q", {"data": "a"})
    client.post("https://api.example/q", {"data": "a"})
    assert n == 1


def test_geo_basics() -> None:
    a, b = (37.0, -122.0), (37.01, -122.0)
    assert haversine(a, b) == pytest.approx(1112, rel=0.01)
    assert path_length([a, b, a]) == pytest.approx(2224, rel=0.01)
    mid = point_along([a, b], haversine(a, b) / 2)
    assert mid[0] == pytest.approx(37.005)
    assert hausdorff([a, b], [a, b]) == pytest.approx(0, abs=1e-6)
    assert hausdorff([a, b], [(37.0, -121.999), (37.01, -121.999)]) == pytest.approx(89, rel=0.02)


def test_elevation_gain_hysteresis() -> None:
    assert elevation_gain([100, 102, 101, 103, 102, 104]) == 0  # noise under threshold
    assert elevation_gain([100, 110, 105, 120]) == pytest.approx(25)
    assert elevation_gain([None, 100, 106]) == pytest.approx(6)


def test_http_retries_invalid_body_and_does_not_cache_it(tmp_path: Path) -> None:
    from trail2gpx.overpass import check_payload

    cfg = Config(cache_dir=tmp_path, cache_ttl=3600)
    bodies = iter([b"<html>busy</html>", b'{"elements": []}'])
    client = HttpClient(
        cfg,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=next(bodies))),
        sleep=lambda s: None,
    )
    assert client.post("https://op/x", {"data": "q"}, validate=check_payload) == b'{"elements": []}'
    assert check_payload(b'{"remark": "runtime error: timeout"}')
