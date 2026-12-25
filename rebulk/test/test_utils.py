#!/usr/bin/env python
# ruff: noqa: RUF001
from __future__ import annotations

import sys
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


@pytest.mark.parametrize(
    ("string", "sub", "start", "end", "expected"),
    [
        ("İabc", "abc", None, None, [1]),
        ("İİabcİabc", "ABC", None, None, [2, 6]),
        ("İabcabc", "abc", 1, None, [1, 4]),
        ("İabcabc", "abc", 2, None, [4]),
        ("İabcabc", "abc", None, 4, [1]),
        ("İabcabc", "abc", None, 3, []),
        ("İİabc", "abc", -3, None, [2]),
        ("İ i I", "i", None, None, [0, 2, 4]),
        ("İ i I", "I", None, None, [0, 2, 4]),
        ("İ i I", "İ", None, None, [0, 2, 4]),
        ("i I", "İ", None, None, [0, 2]),
        ("İstanbul", "istanbul", None, None, [0]),
        ("ISTANBUL", "İstanbul", None, None, [0]),
        ("i\u0307", "İ", None, None, [0]),
        ("İ", "i\u0307", None, None, []),
    ],
)
def test_find_all_ignore_case_dotted_i(
    string: str, sub: str, start: int | None, end: int | None, expected: list[int]
) -> None:
    assert list(find_all(string, sub, start, end, ignore_case=True)) == expected


def test_find_all_ignore_case_in_a_string_without_hash() -> None:
    class ComparedString(str):
        __slots__ = ()
        __hash__ = None  # type: ignore[assignment]

        def __eq__(self, other: object) -> bool:
            return True

    assert list(find_all(ComparedString("xA"), "a", ignore_case=True)) == [1]
    assert list(find_all(ComparedString("Ax"), "a", ignore_case=True)) == [0]


@pytest.mark.parametrize(("sub", "expected"), [("İ", [0]), ("i", [2]), ("I", [4])])
def test_find_all_dotted_i_with_case(sub: str, expected: list[int]) -> None:
    assert list(find_all("İ i I", sub)) == expected


@pytest.mark.parametrize(
    ("string", "sub", "expected"),
    [
        ("ΑΣΑ", "ΑΣ", [0]),
        ("ασα", "ΑΣ", [0]),
        ("ΟΔΟΣ", "οδοσ", [0]),
        ("ΟΔΟΣ", "οδος", [0]),
        ("οδος", "ΟΔΟΣ", [0]),
        ("ΟΔΟΣ.ΑΒ ΟΔΟΣ", "ΟΔΟΣ", [0, 8]),
        ("Σσς ΑΣ", "Σ", [0, 1, 2, 5]),
        ("Σσς ΑΣ", "σ", [0, 1, 2, 5]),
        ("Σσς ΑΣ", "ς", [0, 1, 2, 5]),
        ("İ ΟΔΟΣ.ΑΒ", "ΟΔΟΣ", [2]),
    ],
)
def test_find_all_ignore_case_sigma(string: str, sub: str, expected: list[int]) -> None:
    assert list(find_all(string, sub, ignore_case=True)) == expected


@pytest.mark.parametrize(("sub", "expected"), [("Σ", [0]), ("σ", [1]), ("ς", [2])])
def test_find_all_sigma_with_case(sub: str, expected: list[int]) -> None:
    assert list(find_all("Σσς", sub)) == expected


def test_only_dotted_i_changes_length_when_lowercased() -> None:
    assert [char for char in map(chr, range(sys.maxunicode + 1)) if len(char.lower()) != 1] == ["İ"]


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
