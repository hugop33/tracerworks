"""A project's look (spec tracerworks-dev#157, ticket #159): its colour,
one of the eight pastels, and its trigram, chosen in its settings — else
its rank's pastel and its slug. Two projects never share a trigram.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from tests.tracerworks.fakes import MACHINE_FILE, recorded_settings
from tracerworks.look import PALETTE, color_of, short_of
from tracerworks.machine import load as load_machine
from tracerworks.state_file import (
    PROJECT_BY_KEY,
    State,
    StateFileError,
    assign_project,
    parse,
    project_value,
    render,
    tuned,
)

COLOR = "display.color"
SHORT = "display.short"


def test_the_palette_is_the_eight_pastels_named() -> None:
    assert PALETTE == (
        "blue",
        "peach",
        "teal",
        "pink",
        "sand",
        "mint",
        "slate",
        "brick",
    )


@pytest.mark.parametrize("color", PALETTE)
def test_each_colour_of_the_palette_is_accepted(color: str) -> None:
    read = parse(render(assign_project(State(), "shop", {COLOR: color})))
    assert project_value(read, "shop", COLOR) == color


@pytest.mark.parametrize("color", ["red", "#9fc8f2", "9fc8f2", "Blue", "", 3])
def test_a_colour_off_the_palette_is_refused(color: object) -> None:
    with pytest.raises(StateFileError, match=r"display\.color must be one of"):
        assign_project(State(), "shop", {COLOR: color})


def test_a_colour_off_the_palette_is_refused_from_the_file() -> None:
    with pytest.raises(StateFileError, match=r"display\.color"):
        parse("display_color:\n  shop: red\n")


@pytest.mark.parametrize("short", ["ab", "shp", "tool", "a1b2", "12"])
def test_a_trigram_of_2_to_4_lowercase_letters_or_digits_is_accepted(
    short: str,
) -> None:
    read = parse(render(assign_project(State(), "shop", {SHORT: short})))
    assert project_value(read, "shop", SHORT) == short


@pytest.mark.parametrize("short", ["", "a", "abcde", "SHP", "Shp", "s-p", "s p", 3])
def test_a_trigram_empty_too_long_in_capitals_or_with_a_symbol_is_refused(
    short: object,
) -> None:
    with pytest.raises(StateFileError, match=r"display\.short must be 2 to 4"):
        assign_project(State(), "shop", {SHORT: short})


def test_a_trigram_another_project_bears_is_refused_with_its_name() -> None:
    state = assign_project(State(), "shop", {SHORT: "sh"})
    with pytest.raises(StateFileError, match="'sh' is taken by the project shop"):
        assign_project(state, "tooling", {SHORT: "sh"}, served=("shop", "tooling"))


def test_a_trigram_that_is_another_project_s_slug_is_refused_with_its_name() -> None:
    """Its pill says its slug while it has no trigram of its own."""
    with pytest.raises(StateFileError, match="'shop' is taken by the project shop"):
        assign_project(State(), "tooling", {SHORT: "shop"}, served=("shop", "tooling"))


def test_a_project_keeps_its_own_trigram_or_takes_its_slug() -> None:
    state = assign_project(State(), "shop", {SHORT: "sh"})
    again = assign_project(state, "shop", {SHORT: "sh"}, served=("shop", "tooling"))
    assert project_value(again, "shop", SHORT) == "sh"
    own = assign_project(State(), "shop", {SHORT: "shop"}, served=("shop", "tooling"))
    assert project_value(own, "shop", SHORT) == "shop"


def test_a_file_where_two_projects_share_a_trigram_is_refused() -> None:
    with pytest.raises(StateFileError, match="'sh' is taken by the project"):
        parse("display_short:\n  shop: sh\n  tooling: sh\n")


def test_without_a_setting_the_rank_s_pastel_and_the_slug() -> None:
    machine = load_machine(str(MACHINE_FILE), {})
    looks = [(color_of(p), short_of(p)) for p in machine.projects]
    assert looks == [(PALETTE[i], p.slug) for i, p in enumerate(machine.projects)]


@pytest.mark.parametrize("place", [0, 3, 7, 8, 11])
def test_the_rank_s_pastel_starts_over_past_the_eighth(
    tmp_path: Path, place: int
) -> None:
    settings = replace(recorded_settings(tmp_path), place=place)
    assert color_of(settings) == PALETTE[place % 8]


def test_the_values_set_are_the_look_in_force(tmp_path: Path) -> None:
    settings = recorded_settings(tmp_path)
    state = assign_project(State(), settings.slug, {COLOR: "brick", SHORT: "ow"})
    laid = tuned(settings, state)
    assert (color_of(laid), short_of(laid)) == ("brick", "ow")
    # what the Settings show as their default: the rank's, the slug
    assert PROJECT_BY_KEY[COLOR].read(settings) == PALETTE[0]
    assert PROJECT_BY_KEY[SHORT].read(settings) == settings.slug
