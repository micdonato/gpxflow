"""Fuzzy trail-name matching between AllTrails-style names and OSM names."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

# Words that say "this is a trail" but not *which* trail; ignored when comparing.
GENERIC = {
    "trail", "trails", "path", "track", "loop", "route", "the", "via", "and", "to", "from",
    "out", "back", "hike", "walk", "circuit", "trailhead", "th", "of",
}  # fmt: skip
ABBREVIATIONS = {
    "trl": "trail", "tr": "trail", "mt": "mount", "mtn": "mountain", "pk": "peak",
    "ck": "creek", "cr": "creek", "crk": "creek", "fk": "fork", "lk": "lake", "rd": "road",
    "ave": "avenue", "st": "saint", "ft": "fort", "n": "north", "s": "south",
    "e": "east", "w": "west",
}  # fmt: skip
MATCH_THRESHOLD = 80.0
TIE = 5.0  # names scoring within this of the best are the same trail split in OSM


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = text.replace("'", "")
    words = re.findall(r"[a-z0-9]+", text)
    return " ".join(ABBREVIATIONS.get(w, w) for w in words)


def significant(name: str) -> str:
    return " ".join(w for w in normalize(name).split() if w not in GENERIC)


def similarity(a: str, b: str) -> float:
    """0-100. Mean of token-set and token-sort ratios on significant words.

    token_set alone scores any subset as 100 ("peak" vs "mission peak"); averaging with
    token_sort keeps exact-ish matches high while demoting partial overlaps.
    """
    sa, sb = significant(a), significant(b)
    if not sa or not sb:
        return 0.0
    return (fuzz.token_set_ratio(sa, sb) + fuzz.token_sort_ratio(sa, sb)) / 2


def best_similarity(name: str, targets: list[str]) -> float:
    return max((similarity(name, t) for t in targets if t), default=0.0)


def closest_names(name: str, candidates: Iterable[str], floor: float) -> set[str]:
    """The candidates that are `name`: over `floor` and within TIE of the best. A name OSM
    splits into pieces scores alike; Rogue Valley Trail is not Upper Rogue Valley Trail."""
    scores = {c: similarity(name, c) for c in set(candidates) if c}
    best = max(scores.values(), default=0.0)
    return {c for c, sc in scores.items() if sc >= max(floor, best - TIE)}


@dataclass
class NameHints:
    """Pieces of an AllTrails-style trail name."""

    parts: list[str] = field(default_factory=list)  # destinations / named segments
    trailhead: str | None = None
    vias: list[str] = field(default_factory=list)
    route_type: str | None = None  # 'loop' or 'out-and-back' when the name says so

    @property
    def all_names(self) -> list[str]:
        return [*self.parts, *self.vias]


_ROUTE_WORDS = re.compile(r"\b(loop|out and back|out-and-back|circuit|traverse)\b", re.I)


def parse_trail_name(name: str) -> NameHints:
    """'Mission Peak Loop from Stanford Avenue Staging Area' -> parts=['Mission Peak'], th=...

    Handles 'X from Y', 'X via Y', and lists 'A, B and C Loop'.
    """
    hints = NameHints()
    rest = name.strip()
    m = re.search(r"\s+from\s+(.+)$", rest, re.I)
    if m:
        hints.trailhead = m.group(1).strip()
        rest = rest[: m.start()]
    m = re.search(r"\s+via\s+(.+)$", rest, re.I)
    if m:
        hints.vias = [v.strip() for v in re.split(r",|\s+and\s+", m.group(1)) if v.strip()]
        rest = rest[: m.start()]
    said = _ROUTE_WORDS.search(rest)
    if said:
        word = said.group(1).lower()
        hints.route_type = {"loop": "loop", "circuit": "loop"}.get(
            word, "out-and-back" if word.startswith("out") else None
        )
    rest = _ROUTE_WORDS.sub("", rest).strip(" ,-")
    hints.parts = [p.strip() for p in re.split(r",|\s+and\s+|\s+to\s+", rest) if p.strip()]
    return hints
