#!/usr/bin/env python
from __future__ import annotations

from itertools import islice
from typing import Any

import pytest

from ..utils import extend_safe, find_all


@pytest.mark.parametrize("ignore_case", [False, True])
@pytest.mark.parametrize(("start", "end"), [(None, None), (1, None), (None, 2), (1, 2), (3, 3), (-2, None)])
@pytest.mark.parametrize("string", ["abc", ""])
def test_find_all_empty_sub(string: str, start: int | None, end: int | None, ignore_case: bool) -> None:
    assert list(islice(find_all(string, "", start, end, ignore_case), 5)) == []


@pytest.mark.parametrize("ignore_case", [False, True])
@pytest.mark.parametrize("sub", [None, 0, False])
def test_find_all_falsy_non_string_sub(sub: Any, ignore_case: bool) -> None:
    with pytest.raises((TypeError, AttributeError)):
        next(find_all("abc", sub, ignore_case=ignore_case))


@pytest.mark.parametrize(
    ("sub", "start", "end", "ignore_case", "expected"),
    [
        ("ab", None, None, False, [0, 2, 6]),
        ("ab", None, None, True, [0, 2, 4, 6]),
        ("ab", 1, None, False, [2, 6]),
        ("ab", None, 7, False, [0, 2]),
        ("ab", 1, 7, True, [2, 4]),
        ("ab", -2, None, False, [6]),
        ("aba", None, None, True, [0, 4]),
        ("x", None, None, False, []),
    ],
)
def test_find_all_positions(
    sub: str, start: int | None, end: int | None, ignore_case: bool, expected: list[int]
) -> None:
    assert list(find_all("ababABab", sub, start, end, ignore_case)) == expected


def test_extend_safe_hashable() -> None:
    target = [1, 2]
    extend_safe(target, [2, 3, 3, 4])
    assert target == [1, 2, 3, 4]


def test_extend_safe_unhashable() -> None:
    # Unhashable elements (e.g. introspected list/dict property values) must
    # still be deduplicated via linear membership instead of raising.
    target: list[Any] = [["a"]]
    extend_safe(target, [["a"], ["b"], ["b"]])
    assert target == [["a"], ["b"]]


def test_extend_safe_mixed_falls_back_without_duplicating() -> None:
    # Hashable elements go through the fast set path; the first unhashable one
    # switches to the linear fallback, and already-added elements are not
    # appended twice.
    target: list[Any] = [1]
    extend_safe(target, [1, 2, ["x"], ["x"], 2])
    assert target == [1, 2, ["x"]]
