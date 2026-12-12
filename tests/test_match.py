from __future__ import annotations

from gpxflow.match import closest_names


def test_a_shorter_name_inside_the_trails_is_another_trail() -> None:
    # Rancho San Antonio: Rogue Valley Trail scores 90 against Upper Rogue Valley Trail, over
    # the floor, but it is a different trail; pieces of the same name still count.
    names = ["Upper Rogue Valley Trail", "Rogue Valley Trail", "Upper Rogue Valley Tr"]
    assert closest_names("Upper Rogue Valley Trail", names, 85.0) == {
        "Upper Rogue Valley Trail",
        "Upper Rogue Valley Tr",
    }
    assert closest_names("Rogue Valley Trail", names, 85.0) == {"Rogue Valley Trail"}
