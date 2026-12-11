"""Compare a rendered track against the AllTrails targets."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from gpxflow.brouter import Track
from gpxflow.geo import elevation_gain

LENGTH_TOLERANCE = 0.10
GAIN_TOLERANCE = 0.20
GAIN_HYSTERESIS_M = 5.0


@dataclass
class Metric:
    name: str
    actual: float | None
    target: float | None
    tolerance: float

    @property
    def delta(self) -> float | None:
        if self.actual is None or self.target is None:
            return None
        return self.actual - self.target

    @property
    def relative(self) -> float | None:
        if self.delta is None or not self.target:
            return None
        return self.delta / self.target

    @property
    def ok(self) -> bool | None:
        """None when there is nothing to compare (no target, or no elevation)."""
        rel = self.relative
        return None if rel is None else abs(rel) <= self.tolerance

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "delta": self.delta, "relative": self.relative, "ok": self.ok}


@dataclass
class Validation:
    length: Metric
    gain: Metric
    brouter_ascend: float | None  # BRouter's own filtered ascend, reported alongside

    @property
    def missed(self) -> list[Metric]:
        return [m for m in (self.length, self.gain) if m.ok is False]

    @property
    def ok(self) -> bool:
        return not self.missed

    def as_dict(self) -> dict[str, Any]:
        return {
            "length": self.length.as_dict(),
            "gain": self.gain.as_dict(),
            "brouter_ascend": self.brouter_ascend,
            "ok": self.ok,
        }


def track_gain(track: Track) -> float | None:
    if all(e is None for e in track.elevations):
        return None
    return elevation_gain(track.elevations, GAIN_HYSTERESIS_M)


def validate(track: Track, target_length: float, target_gain: float | None) -> Validation:
    # BRouter's filtered ascend smooths SRTM's point-to-point jitter; summing the raw
    # points over-counts it (Dool loop, Big Basin: 776 m raw vs 570 m filtered vs
    # AllTrails' 565 m). The raw sum is the fallback for tracks without it.
    gain = track.ascend if track.ascend is not None else track_gain(track)
    return Validation(
        length=Metric("length", track.length, target_length, LENGTH_TOLERANCE),
        gain=Metric("gain", gain, target_gain, GAIN_TOLERANCE),
        brouter_ascend=track.ascend,
    )
