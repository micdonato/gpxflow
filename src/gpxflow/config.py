"""Configuration: defaults, then ~/.config/gpxflow/config.toml, then GPXFLOW_* env vars."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

DEFAULT_CONTACT = "https://github.com/micdonato/gpxflow"


def _xdg(var: str, fallback: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / fallback)


def default_config_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "gpxflow" / "config.toml"


@dataclass(frozen=True)
class Config:
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    photon_url: str = "https://photon.komoot.io"
    brouter_url: str = "https://brouter.de/brouter"
    brouter_profile: str = "hiking-mountain"
    # Shown in the User-Agent so service operators can reach the project.
    contact: str = DEFAULT_CONTACT
    cache_dir: Path = field(default_factory=lambda: _xdg("XDG_CACHE_HOME", ".cache") / "gpxflow")
    # Seconds; 0 disables the cache.
    cache_ttl: int = 7 * 24 * 3600
    timeout: float = 90.0
    max_retries: int = 7

    @property
    def user_agent(self) -> str:
        from gpxflow import __version__

        return f"gpxflow/{__version__} (+{self.contact})"


def _coerce(name: str, raw: object) -> object:
    target = {f.name: f for f in fields(Config)}[name]
    kind = target.type if isinstance(target.type, str) else target.type.__name__
    if kind == "int":
        return int(raw)  # type: ignore[arg-type]
    if kind == "float":
        return float(raw)  # type: ignore[arg-type]
    if kind == "Path":
        return Path(str(raw)).expanduser()
    return str(raw)


def load_config(path: Path | None = None, env: dict[str, str] | None = None) -> Config:
    env = dict(os.environ) if env is None else env
    path = path or default_config_path()
    names = {f.name for f in fields(Config)}
    values: dict[str, object] = {}
    if path.is_file():
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        unknown = set(data) - names
        if unknown:
            raise ValueError(f"{path}: unknown config keys: {', '.join(sorted(unknown))}")
        values.update(data)
    for name in names:
        key = f"GPXFLOW_{name.upper()}"
        if env.get(key):
            values[name] = env[key]
    return replace(Config(), **{k: _coerce(k, v) for k, v in values.items()})
