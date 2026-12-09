"""How a bug's title names a test (tracerworks-dev#99): the whole id as it
is, spaces included, or the function's name alone — never a neighbour.

#98, 01/12: three open bugs in a served project for one test, its parameter holding a
space, the title cut into words where the id was never found again.
"""

from __future__ import annotations

import pytest

from tracerworks.flaky_titles import names, names_by_id, titled

PLAIN = "tests/test_files.py::test_the_file_moves"
SPACED = (
    "tests/test_address_scan.py::"
    "test_a_trapped_text_is_read_in_well_under_200_ms[@a repeated]"
)


@pytest.mark.parametrize(
    ("test", "title"),
    [
        (PLAIN, f"Flaky test: {PLAIN}"),
        (PLAIN, f"Flaky test in the merge queue: `{PLAIN}` again"),
        (SPACED, f"Flaky test: {SPACED}"),
        (SPACED, f"Flaky test in the merge queue: {SPACED}"),
        (SPACED, f'Flaky: "{SPACED}" reads 201 ms'),
        ('t.py::test_q["a b"]', 'Flaky test: t.py::test_q["a b"]'),
        (PLAIN, "Flaky test in the merge queue: `test_the_file_moves`"),
        (SPACED, "test_a_trapped_text_is_read_in_well_under_200_ms is slow"),
        (SPACED, f"Slow: {SPACED.split('[')[0]}"),
        (SPACED, f"Slow: {SPACED.split('[')[0].removeprefix('tests/')}"),
    ],
)
def test_a_title_naming_the_test_is_recognised(test: str, title: str) -> None:
    assert names(test, title)


@pytest.mark.parametrize(
    ("test", "title"),
    [
        (PLAIN, "Flaky test in the merge queue: test_the_file_moves_on"),
        (PLAIN, "Flaky test: tests/test_files.py::test_the_file_moves_on"),
        (PLAIN, "Flaky test: tests/other/test_files.py::test_the_file_moves"),
        (PLAIN, "Flaky: tests/integration/test_other.py::test_the_file_moves"),
        (SPACED, f"Flaky test: {SPACED.replace('@a repeated', 'glued letters')}"),
        (SPACED, f"Flaky test: {SPACED}z"),
        (PLAIN, f"Flaky test: {PLAIN}::inner"),
        ('t.py::test_q["a b"]', 'Flaky test: t.py::test_q["a c"]'),
        (PLAIN, "The dashboard forgets the spec"),
        (PLAIN, ""),
    ],
)
def test_a_neighbour_or_a_foreign_title_is_not(test: str, title: str) -> None:
    assert not names(test, title)


def test_the_two_titles_the_factory_writes_give_their_test_back() -> None:
    assert titled(f"Flaky test: {SPACED}") == SPACED
    assert titled(f"Flaky test in the merge queue: {SPACED}") == SPACED
    assert titled("Flaky: `test_the_file_moves` reads 3601") is None


def test_a_duplicate_is_only_a_title_naming_the_whole_id() -> None:
    """A bug written by hand naming the function alone is adopted, never a
    reason to close another parameter's bug onto it."""
    assert names_by_id(SPACED, f"Flaky test: {SPACED}")
    assert names(SPACED, "test_a_trapped_text_is_read_in_well_under_200_ms is slow")
    assert not names_by_id(
        SPACED, "test_a_trapped_text_is_read_in_well_under_200_ms is slow"
    )


def test_a_title_names_a_test_by_its_id_or_its_function() -> None:
    """#2224's cases, word by word then, still true."""
    test = "tests/tracerworks/test_quality.py::test_the_file_moves"
    assert names(test, f"Flaky test: {test}")
    assert names(test, "Flaky test in the merge queue: `test_the_file_moves`")
    assert not names(test, "Flaky test in the merge queue: test_the_file_moves_on")
