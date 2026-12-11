from __future__ import annotations

import pytest

from gpxflow.brouter import Track
from gpxflow.validate import validate


def _track(length: float, elevations: list[float | None], ascend: float | None = None) -> Track:
    pts = [(37.5, -121.9)] * len(elevations)
    return Track(pts, elevations, length, ascend, "brouter")


def test_within_tolerance() -> None:
    v = validate(_track(9668, [0, 100, 50, 200], 160), 9817, 170)
    assert v.length.delta == pytest.approx(-149)
    assert v.length.ok and v.gain.actual == 160 and v.gain.ok
    assert v.brouter_ascend == 160 and v.ok


def test_misses_are_reported() -> None:
    v = validate(_track(12000, [0, 100], None), 9817, 300)
    assert v.length.ok is False and v.gain.ok is False
    assert [m.name for m in v.missed] == ["length", "gain"] and not v.ok


def test_gain_prefers_brouter_ascend() -> None:
    noisy = [100, 120, 100, 120, 100, 120]
    assert validate(_track(1000, noisy, 20), 1000, None).gain.actual == 20


def test_gain_hysteresis_ignores_noise() -> None:
    noisy = [100, 104, 101, 104, 100, 103, 120]
    assert validate(_track(1000, noisy), 1000, None).gain.actual == 20


def test_no_elevation_is_unvalidated_not_a_miss() -> None:
    v = validate(_track(9817, [None, None]), 9817, 654)
    assert v.gain.actual is None and v.gain.ok is None and v.ok
