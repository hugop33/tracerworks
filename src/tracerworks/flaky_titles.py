"""How a bug's title names a flaky test (tracerworks-dev#99).

Both rules that open a flaky test's bug — the merge queue's (#2130) and the
factory's own (`flaky_bugs`, #2224) — first look for the open `bug` whose
title names the test, and promise never two. They looked among the title's
WORDS: a parametrized id holding a space (`…[@a repeated]`, #98) was cut in
two and never found again, and each new failure opened one more bug.

A title names a test when it holds:
- its whole id, as it is, spaces and quotes around it included;
- or its function's name alone: as a word of its own (a bug written by
  hand), or at the end of a path of the test's own file (`file::name`,
  without a parameter). Another file's test of the same name, a longer
  neighbour (`test_a` and `test_ab`) or another parameter are other tests.

The two titles the factory writes (`texts.FLAKY_BUG_TITLE`,
`texts.FLAKY_SELF_TITLE`) do not change: a served project's
quarantine reads them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from tracerworks import texts

#: a word of an id: a path, `::`, a function's name — never a space
_TOKEN = re.compile(r"[\w./:\-]+")
#: a character of a path, before an id: the title names a longer path
_INSIDE = re.compile(r"[\w./\-]")
#: a character after an id: a longer name, a parameter, a nested name
_ON_PLAIN = re.compile(r"[\w\[:]")
_ON_PARAMETER = re.compile(r"\w")


def names(test: str, title: str) -> bool:
    """Whether `title` names `test` (the pytest id)."""
    return names_by_id(test, title) or _by_function(test, title)


def oldest(test: str, bugs: Iterable[tuple[int, str]]) -> int | None:
    """The oldest open bug naming `test` (the smallest number): the one kept."""
    return min((n for n, title in bugs if names(test, title)), default=None)


def titled(title: str) -> str | None:
    """The test a title the factory writes names; None for any other title."""
    for form in (texts.FLAKY_SELF_TITLE, texts.FLAKY_BUG_TITLE):
        head, _, tail = form.partition("{test}")
        if title.startswith(head) and title.endswith(tail):
            test = title[len(head) : len(title) - len(tail)].strip()
            if "::" in test:
                return test
    return None


def names_by_id(test: str, title: str) -> bool:
    """Whether `title` holds the id itself, bounded: nothing of a path
    before it, nothing of a longer name, a parameter or a nested name after
    it. Only such a title is a duplicate to close: a bug naming the function
    alone, written by hand, may be another parameter's."""
    start = title.find(test)
    while start != -1:
        end = start + len(test)
        before = title[start - 1] if start else ""
        after = title[end] if end < len(title) else ""
        on = _ON_PARAMETER if test.endswith("]") else _ON_PLAIN
        if not (before and _INSIDE.match(before)) and not (after and on.match(after)):
            return True
        start = title.find(test, start + 1)
    return False


def _by_function(test: str, title: str) -> bool:
    """The function's name alone: a word of its own, or the end of a path
    of the test's own file — never followed by a parameter."""
    base = test.split("[", 1)[0]
    function = base.split("::")[-1]
    for match in _TOKEN.finditer(title):
        word = match.group().rstrip(".:")
        if title[match.start() + len(word) : match.start() + len(word) + 1] == "[":
            continue  # a parameter: its whole id is the only way to name it
        if word == function or (
            "::" in word and (base == word or base.endswith(("/" + word, ":" + word)))
        ):
            return True
    return False
