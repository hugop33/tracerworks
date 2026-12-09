"""A project's look (spec tracerworks-dev#157): its colour and its trigram,
on every screen where the project is — its pills, the project filter, the
panels, Measures.

Each is a setting of the project (`display.color`, `display.short`). The
colour is one of the eight pastels of a fixed palette: a hex free of it
would lose the contrast on the dark ground, and a state's colour would
read as a state. Without one chosen, its rank's pastel — its place in the
machine file, the palette starting over past its eighth —, as before the
setting. The trigram is 2 to 4 lowercase letters or digits, one project's
on the machine; without one, its slug. The web app draws each name's
pastel (`web/src/live/projects.ts`, `HUES`).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping

from tracerworks.settings import Settings

#: The eight pastels, by name, in the order of the ranks.
PALETTE: tuple[str, ...] = (
    "blue",
    "peach",
    "teal",
    "pink",
    "sand",
    "mint",
    "slate",
    "brick",
)
#: A trigram: what a pill says.
SHORT = re.compile(r"[a-z0-9]{2,4}")
#: Its rule, as the Settings write it under its field.
SHORT_RULE = "2 to 4 lowercase letters or digits, one project's on the machine."


def color_of(settings: Settings) -> str:
    """The project's colour in force: its own, else its rank's."""
    return settings.color or PALETTE[settings.place % len(PALETTE)]


def short_of(settings: Settings) -> str:
    """The project's trigram in force: its own, else its slug."""
    return settings.short or settings.slug


def taken_by(
    slug: str, short: str, shorts: Mapping[str, str], served: Collection[str]
) -> str | None:
    """The other project whose pill already says `short`, or None: its own
    trigram (`shorts`, by slug), else its slug when it has none."""
    for other in sorted({*shorts, *served} - {slug}):
        if shorts.get(other, other) == short:
            return other
    return None
