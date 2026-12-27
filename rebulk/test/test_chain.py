#!/usr/bin/env python
from __future__ import annotations

import copy
import re
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import pytest

from rebulk.pattern import FunctionalPattern, Pattern, RePattern, StringPattern

from .. import remodule
from ..chain import Chain, _BuiltState
from ..match import Match, Matches
from ..rebulk import Rebulk
from ..validators import chars_before, chars_surround

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def test_chain_close() -> None:
    rebulk = Rebulk()
    ret = rebulk.chain().close()

    assert ret == rebulk
    assert len(rebulk.effective_patterns()) == 1


def test_build_chain() -> None:
    rebulk = Rebulk()

    def digit(input_string: str) -> tuple[int, int] | None:
        i = input_string.find("1849")
        if i > -1:
            return i, i + len("1849")
        return None

    builder: Any = rebulk.chain()
    ret = (
        builder.functional(digit)
        .string("test")
        .repeater(2)
        .string("x")
        .repeater("{1,3}")
        .string("optional")
        .repeater("?")
        .regex("f?x")
        .repeater("+")
        .close()
    )

    assert ret == rebulk
    assert len(rebulk.effective_patterns()) == 1

    chain = rebulk.effective_patterns()[0]
    assert isinstance(chain, Chain)

    assert len(chain.parts) == 5

    assert isinstance(chain.parts[0].pattern, FunctionalPattern)
    assert chain.parts[0].repeater_start == 1
    assert chain.parts[0].repeater_end == 1

    assert isinstance(chain.parts[1].pattern, StringPattern)
    assert chain.parts[1].repeater_start == 2
    assert chain.parts[1].repeater_end == 2

    assert isinstance(chain.parts[2].pattern, StringPattern)
    assert chain.parts[2].repeater_start == 1
    assert chain.parts[2].repeater_end == 3

    assert isinstance(chain.parts[3].pattern, StringPattern)
    assert chain.parts[3].repeater_start == 0
    assert chain.parts[3].repeater_end == 1

    assert isinstance(chain.parts[4].pattern, RePattern)
    assert chain.parts[4].repeater_start == 1
    assert chain.parts[4].repeater_end is None


@pytest.mark.parametrize(
    ("repeater", "start", "end"),
    [
        ("{2}", 2, 2),
        ("{ 2 }", 2, 2),
        ("{12}", 12, 12),
        ("{0}", 0, 0),
        ("{2,}", 2, None),
        ("{ 2 , }", 2, None),
        ("{,3}", 0, 3),
        ("{2,3}", 2, 3),
        ("{ 2 , 3 }", 2, 3),
    ],
)
def test_repeater_bounds(repeater: str, start: int, end: int | None) -> None:
    part = Rebulk().chain().string("a").repeater(repeater)

    assert (part.repeater_start, part.repeater_end) == (start, end)


@pytest.mark.parametrize("repeater", [2, "2", "{2}"])
def test_repeater_exact(repeater: int | str) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").repeater(repeater)

    assert [(match.span, match.value) for match in rebulk.matches("aaaaa")] == [((0, 2), "aa"), ((2, 4), "aa")]


def test_chain_defaults() -> None:
    rebulk = Rebulk()
    rebulk.defaults(validator=lambda x: x.value.startswith("t"), ignore_names=["testIgnore"], children=True)

    chain: Any = rebulk.chain()
    chain.regex("(?P<test>test)").regex(" ").repeater("*").regex("(?P<best>best)").regex(" ").repeater("*").regex(
        "(?P<testIgnore>testIgnore)"
    )
    matches = rebulk.matches("test best testIgnore")

    assert len(matches) == 1
    assert matches[0].name == "test"


def test_chain_with_validators() -> None:
    def chain_validator(match: Match) -> bool:
        return bool(match.value.startswith("t") and match.value.endswith("t"))

    def default_validator(match: Match) -> bool:
        return bool(match.value.startswith("t") and match.value.endswith("g"))

    def custom_validator(match: Match) -> bool:
        return bool(match.value.startswith("b") and match.value.endswith("t"))

    rebulk = Rebulk()
    rebulk.defaults(children=True, validator=default_validator)

    chain: Any = rebulk.chain(validate_all=True, validator={"__parent__": chain_validator})
    chain.regex("(?P<test>testing)", validator=default_validator).repeater("+").regex(" ").repeater("+").regex(
        "(?P<best>best)", validator=custom_validator
    ).repeater("+")
    matches = rebulk.matches("some testing best end")

    assert len(matches) == 2
    assert matches[0].name == "test"
    assert matches[1].name == "best"


def test_matches_docs() -> None:
    rebulk = (
        Rebulk()
        .regex_defaults(flags=re.IGNORECASE)
        .defaults(children=True, formatter={"episode": int, "version": int})
        .chain()
        .regex(r"e(?P<episode>\d{1,4})")
        .repeater(1)
        .regex(r"v(?P<version>\d+)")
        .repeater("?")
        .regex(r"[ex-](?P<episode>\d{1,4})")
        .repeater("*")
        .close()
    )  # .repeater(1) could be omitted as it's the default behavior

    result = rebulk.matches("This is E14v2-15-16-17").to_dict()  # converts matches to dict

    assert "episode" in result
    assert result["episode"] == [14, 15, 16, 17]
    assert "version" in result
    assert result["version"] == 2


def test_matches() -> None:
    rebulk = Rebulk()

    def digit(input_string: str) -> tuple[int, int] | None:
        i = input_string.find("1849")
        if i > -1:
            return i, i + len("1849")
        return None

    input_string = "1849testtestxxfixfux_foxabc1849testtestxoptionalfoxabc"

    chain = (
        rebulk.chain()
        .functional(digit)
        .string("test")
        .hidden()
        .repeater(2)
        .string("x")
        .hidden()
        .repeater("{1,3}")
        .string("optional")
        .hidden()
        .repeater("?")
        .regex("f.?x", name="result")
        .repeater("+")
        .close()
    )

    matches = chain.matches(input_string)

    assert len(matches) == 2
    children = matches[0].children

    assert children[0].value == "1849"
    assert children[1].value == "fix"
    assert children[2].value == "fux"

    children = matches[1].children
    assert children[0].value == "1849"
    assert children[1].value == "fox"

    input_string = "_1850testtestxoptionalfoxabc"
    matches = chain.matches(input_string)

    assert len(matches) == 0

    input_string = "_1849testtesttesttestxoptionalfoxabc"
    matches = chain.matches(input_string)

    assert len(matches) == 0

    input_string = "_1849testtestxxxxoptionalfoxabc"
    matches = chain.matches(input_string)

    assert len(matches) == 0

    input_string = "_1849testtestoptionalfoxabc"
    matches = chain.matches(input_string)

    assert len(matches) == 0

    input_string = "_1849testtestxoptionalabc"
    matches = chain.matches(input_string)

    assert len(matches) == 0

    input_string = "_1849testtestxoptionalfaxabc"
    matches = chain.matches(input_string)

    assert len(matches) == 1
    children = matches[0].children

    assert children[0].value == "1849"
    assert children[1].value == "fax"


def test_matches_2() -> None:
    rebulk = (
        Rebulk()
        .regex_defaults(flags=re.IGNORECASE)
        .defaults(children=True, formatter={"episode": int, "version": int})
        .chain()
        .regex(r"e(?P<episode>\d{1,4})")
        .regex(r"v(?P<version>\d+)")
        .repeater("?")
        .regex(r"[ex-](?P<episode>\d{1,4})")
        .repeater("*")
        .close()
    )

    matches = rebulk.matches("This is E14v2-15E16x17")
    assert len(matches) == 5

    assert matches[0].name == "episode"
    assert matches[0].value == 14

    assert matches[1].name == "version"
    assert matches[1].value == 2

    assert matches[2].name == "episode"
    assert matches[2].value == 15

    assert matches[3].name == "episode"
    assert matches[3].value == 16

    assert matches[4].name == "episode"
    assert matches[4].value == 17


def test_matches_3() -> None:
    alt_dash = (r"@", r"[\W_]")  # abbreviation

    match_names = ["season", "episode"]
    other_names = ["screen_size", "video_codec", "audio_codec", "audio_channels", "container", "date"]

    rebulk = Rebulk()
    rebulk.defaults(
        formatter={"season": int, "episode": int},
        tags=["SxxExx"],
        abbreviations=[alt_dash],
        private_names=["episodeSeparator", "seasonSeparator"],
        children=True,
        private_parent=True,
        conflict_solver=lambda match, other: (
            match if match.name in match_names and other.name in other_names else "__default__"
        ),
    )

    chain: Any = rebulk.chain()
    chain.defaults(children=True, private_parent=True).regex(r"(?P<season>\d+)@?x@?(?P<episode>\d+)").regex(
        r"(?P<episodeSeparator>x|-|\+|&)(?P<episode>\d+)"
    ).repeater("*").close().chain().defaults(children=True, private_parent=True).regex(
        r"S(?P<season>\d+)@?(?:xE|Ex|E|x)@?(?P<episode>\d+)"
    ).regex(r"(?:(?P<episodeSeparator>xE|Ex|E|x|-|\+|&)(?P<episode>\d+))").repeater("*").close().chain().defaults(
        children=True, private_parent=True
    ).regex(r"S(?P<season>\d+)").regex(r"(?P<seasonSeparator>S|-|\+|&)(?P<season>\d+)").repeater("*")

    matches = rebulk.matches("test-01x02-03")
    assert len(matches) == 3

    assert matches[0].name == "season"
    assert matches[0].value == 1

    assert matches[1].name == "episode"
    assert matches[1].value == 2

    assert matches[2].name == "episode"
    assert matches[2].value == 3

    matches = rebulk.matches("test-S01E02-03")

    assert len(matches) == 3
    assert matches[0].name == "season"
    assert matches[0].value == 1

    assert matches[1].name == "episode"
    assert matches[1].value == 2

    assert matches[2].name == "episode"
    assert matches[2].value == 3

    matches = rebulk.matches("test-S01-02-03-04")

    assert len(matches) == 4
    assert matches[0].name == "season"
    assert matches[0].value == 1

    assert matches[1].name == "season"
    assert matches[1].value == 2

    assert matches[2].name == "season"
    assert matches[2].value == 3

    assert matches[3].name == "season"
    assert matches[3].value == 4


def test_matches_4() -> None:
    seps_surround = partial(chars_surround, " ")

    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(validate_all=True, children=True)
    rebulk.defaults(private_names=["episodeSeparator", "seasonSeparator"], private_parent=True)

    chain: Any = rebulk.chain(validator={"__parent__": seps_surround}, formatter={"episode": int, "version": int})
    chain.defaults(formatter={"episode": int, "version": int}).regex(r"e(?P<episode>\d{1,4})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(r"(?P<episodeSeparator>e|x|-)(?P<episode>\d{1,4})").repeater("*")

    matches = rebulk.matches("Some Series E01E02E03")
    assert len(matches) == 3

    assert matches[0].value == 1
    assert matches[1].value == 2
    assert matches[2].value == 3


def test_matches_5() -> None:
    seps_surround = partial(chars_surround, " ")

    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)

    chain: Any = rebulk.chain(
        private_names=["episodeSeparator", "seasonSeparator"],
        validate_all=True,
        validator={"__parent__": seps_surround},
        children=True,
        private_parent=True,
        formatter={"episode": int, "version": int},
    )
    chain.defaults(children=True, private_parent=True).regex(r"e(?P<episode>\d{1,4})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(r"(?P<episodeSeparator>e|x|-)(?P<episode>\d{1,4})").repeater("{2,3}")

    matches = rebulk.matches("Some Series E01E02E03")
    assert len(matches) == 3

    matches = rebulk.matches("Some Series E01E02")
    assert len(matches) == 0

    matches = rebulk.matches("Some Series E01E02E03E04E05E06")  # Parent can't be validated, so no results at all
    assert len(matches) == 0


def test_matches_6() -> None:
    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(
        private_names=["episodeSeparator", "seasonSeparator"],
        validate_all=True,
        validator=None,
        children=True,
        private_parent=True,
    )

    chain: Any = rebulk.chain(formatter={"episode": int, "version": int})
    chain.defaults(children=True, private_parent=True).regex(r"e(?P<episode>\d{1,4})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(r"(?P<episodeSeparator>e|x|-)(?P<episode>\d{1,4})").repeater("{2,3}")

    matches = rebulk.matches("Some Series E01E02E03")
    assert len(matches) == 3

    matches = rebulk.matches("Some Series E01E02")
    assert len(matches) == 0

    matches = rebulk.matches("Some Series E01E02E03E04E05E06")  # No validator on parent, so it should give 4 episodes.
    assert len(matches) == 4


def test_matches_7() -> None:
    seps_surround = partial(chars_surround, " .-/")
    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(children=True, private_parent=True)

    chain: Any = rebulk.chain()
    chain.regex(r"S(?P<season>\d+)", validate_all=True, validator={"__parent__": seps_surround}).regex(
        r"[ -](?P<season>\d+)", validator=seps_surround
    ).repeater("*")

    matches = rebulk.matches("Some S01")
    assert len(matches) == 1
    matches[0].value = 1

    matches = rebulk.matches("Some S01-02")
    assert len(matches) == 2
    matches[0].value = 1
    matches[1].value = 2

    matches = rebulk.matches("programs4/Some S01-02")
    assert len(matches) == 2
    matches[0].value = 1
    matches[1].value = 2

    matches = rebulk.matches("programs4/SomeS01middle.S02-03.andS04here")
    assert len(matches) == 2
    matches[0].value = 2
    matches[1].value = 3

    matches = rebulk.matches("Some 02.and.S04-05.here")
    assert len(matches) == 2
    matches[0].value = 4
    matches[1].value = 5


@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        ("12 3x", []),
        ("12 34x", [((3, 6), "34x")]),
        ("123x", [((1, 4), "23x")]),
        ("1234x 5 67x", [((2, 5), "34x"), ((8, 11), "67x")]),
    ],
)
def test_chain_retried_after_its_first_match(input_string: str, expected: list[tuple[tuple[int, int], str]]) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", name="digit").regex(r"\d", name="digit").string("x", name="end")

    matches = rebulk.matches(input_string)

    assert [(match.span, match.raw) for match in matches] == expected
    for match in matches:
        assert "".join(child.raw or "" for child in match.children) == match.raw


def _strip_spaces(match: Match) -> bool:
    match.end = match.start + len((match.raw or "").rstrip(" "))
    return True


@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        (" 12 x", []),
        (" 12", []),
        ("12x", [((0, 3), "12x")]),
        (" 12 34x", [((3, 7), " 34x")]),
    ],
)
def test_chain_retried_further_than_an_emptied_child(
    input_string: str, expected: list[tuple[tuple[int, int], str]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"( *)(\d)", children=True, validator={"__children__": _strip_spaces}).regex(r"\d").string("x")

    assert [(match.span, match.raw) for match in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize("hidden", [False, True])
def test_chain_retried_further_than_an_emptied_part(hidden: bool) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r" |\d", validator=_strip_spaces).hidden(hidden).string("x", name="end")

    matches = rebulk.matches(" 1 2x")

    assert [match.end for match in matches] == [5]


def _strip_dashes(match: Match) -> bool:
    match.end = match.start + len((match.raw or "").rstrip("-"))
    return True


@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        ("a - b", [((0, 1), "a"), ((4, 5), "b")]),
        ("-- a-- b--", [((3, 4), "a"), ((7, 8), "b")]),
        ("-", []),
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_chain_goes_on_after_an_emptied_match(
    nested: bool, input_string: str, expected: list[tuple[tuple[int, int], str]]
) -> None:
    rebulk = Rebulk()
    if nested:
        rebulk.chain().chain(validator=_strip_dashes).regex(r"[\w-]+")
    else:
        rebulk.chain().regex(r"[\w-]", validator=_strip_dashes)

    assert [(match.span, match.raw) for match in rebulk.matches(input_string)] == expected


def _empty_year(match: Match) -> bool:
    if match.raw == "2024":
        match.end = match.start
    return True


def _empty_and_refuse_year(match: Match) -> bool:
    return _empty_year(match) and match.end > match.start


def _empty_year_in_its_middle(match: Match) -> bool:
    if match.raw == "2024":
        match.start = match.end = match.start + 2
    return True


@pytest.mark.parametrize("validator", [_empty_year, _empty_and_refuse_year, _empty_year_in_its_middle])
@pytest.mark.parametrize(
    "build",
    [
        lambda chain, validator: chain.regex(r"\d+", validator=validator),
        lambda chain, validator: chain.regex(r"\d+", validator=validator).repeater("+"),
        lambda chain, validator: chain.regex(r"(\d+)", children=True, validator={"__children__": validator}),
        lambda chain, validator: chain.regex(r"\d+", validator=validator, post_processor=lambda matches, _: matches),
        lambda chain, validator: chain.chain(validator=validator).regex(r"\d+"),
        lambda chain, validator: chain.chain().chain(validator=validator).regex(r"\d+"),
    ],
    ids=["part", "repeated part", "child", "post-processed part", "nested", "deeply nested"],
)
@pytest.mark.parametrize(
    ("input_string", "expected"), [("2024 7", [(5, 6)]), ("x2024 7", [(6, 7)]), ("7 2024", [(0, 1)]), ("2024", [])]
)
def test_chain_goes_on_after_the_whole_emptied_text(
    build: Callable[[Any, Callable[[Match], bool]], Any],
    validator: Callable[[Match], bool],
    input_string: str,
    expected: list[tuple[int, int]],
) -> None:
    rebulk = Rebulk()
    build(rebulk.chain(), validator)

    assert [match.span for match in rebulk.matches(input_string) if match] == expected


def test_nested_chain_emptied_and_refused_gives_its_first_parts() -> None:
    rebulk = Rebulk()
    rebulk.chain().chain(validator=_empty_and_refuse_year).regex(r"\d").repeater("+")

    assert [match.span for match in rebulk.matches("2024 7")] == [(0, 3), (3, 4), (5, 6)]


@pytest.mark.parametrize("nested", [False, True])
def test_chain_part_follows_the_whole_emptied_text(nested: bool) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if nested:
        chain.chain(validator=_empty_year).regex(r"\d+")
    else:
        chain.regex(r"\d+", validator=_empty_year)
    chain.string("x")

    assert [match.span for match in rebulk.matches("2024x 7x")] == [(4, 5), (6, 8)]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        ("a2024b 7", [["a", "b"], ["7"]]),
        ("2024b2024", [["b"]]),
        ("a2024", [["a"]]),
        ("a2024 2024b", [["a"], ["b"]]),
    ],
)
def test_chain_repetition_follows_the_whole_emptied_text(
    nested: bool, input_string: str, expected: list[list[str]]
) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if nested:
        chain.chain(validator=_empty_year).regex(r"\d+|[a-z]")
    else:
        chain.regex(r"\d+|[a-z]", validator=_empty_year)
    chain._chain.parts[0].repeater("+")

    matches = rebulk.matches(input_string)

    # A nested chain gives its own match next to the one of its part.
    assert [list(dict.fromkeys(child.raw for child in match.children)) for match in matches] == expected


def test_chain_part_starts_with_an_emptied_repetition() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("=").regex(r"\d+|[a-z]", validator=_empty_year).repeater("+")

    matches = rebulk.matches("=2024b 7")

    assert [[child.raw for child in match.children] for match in matches] == [["=", "b"]]


def test_nested_chain_goes_on_after_the_emptied_text_of_its_last_part() -> None:
    rebulk = Rebulk()
    chain = rebulk.chain()
    chain.chain().string("a").regex(r"\d+", validator=_empty_year)
    chain.string("x")

    assert [match.span for match in rebulk.matches("a2024x")] == [(0, 6)]


@pytest.mark.parametrize("nested", [False, True])
def test_chain_goes_on_from_the_new_end_of_a_shortened_match(nested: bool) -> None:
    def cut(match: Match) -> bool:
        match.end = min(match.end, match.start + 3)
        return True

    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if nested:
        chain.chain(validator=cut).regex(r"\w+")
    else:
        chain.regex(r"\w+", validator=cut)

    assert [match.raw for match in rebulk.matches("foobar baz")] == ["foo", "bar", "baz"]


def test_chain_goes_on_from_the_raw_end_set_on_an_emptied_match() -> None:
    def validator(match: Match) -> bool:
        if match.raw == "2024":
            match.end = match.start
            match.raw_end = match.start + 2
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d+", validator=validator)

    assert [match.span for match in rebulk.matches("2024 7")] == [(2, 4), (5, 6)]


def test_chain_attempt_starts_further_than_a_raw_end_moved_back() -> None:
    def validator(match: Match) -> bool:
        match.raw_end = match.start
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", validator=validator)

    assert [match.span for match in rebulk.matches("1 2")] == [(0, 1), (2, 3)]


def test_chain_breaker() -> None:
    def chain_breaker(matches: Matches) -> bool:
        seasons = matches.named("season")
        return bool(len(seasons) > 1 and seasons[-1].value - seasons[-2].value > 10)

    seps_surround = partial(chars_surround, " .-/")
    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(children=True, private_parent=True, formatter={"season": int})

    chain: Any = rebulk.chain(chain_breaker=chain_breaker)
    chain.regex(r"S(?P<season>\d+)", validate_all=True, validator={"__parent__": seps_surround}).regex(
        r"[ -](?P<season>\d+)", validator=seps_surround
    ).repeater("*")

    matches = rebulk.matches("Some S01-02-03-50-51")
    assert len(matches) == 3
    matches[0].value = 1
    matches[1].value = 2
    matches[2].value = 3


def test_chain_breaker_defaults() -> None:
    def chain_breaker(matches: Matches) -> bool:
        seasons = matches.named("season")
        return bool(len(seasons) > 1 and seasons[-1].value - seasons[-2].value > 10)

    seps_surround = partial(chars_surround, " .-/")
    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(chain_breaker=chain_breaker, children=True, private_parent=True, formatter={"season": int})

    chain: Any = rebulk.chain()
    chain.regex(r"S(?P<season>\d+)", validate_all=True, validator={"__parent__": seps_surround}).regex(
        r"[ -](?P<season>\d+)", validator=seps_surround
    ).repeater("*")

    matches = rebulk.matches("Some S01-02-03-50-51")
    assert len(matches) == 3
    matches[0].value = 1
    matches[1].value = 2
    matches[2].value = 3


def test_chain_breaker_defaults2() -> None:
    def chain_breaker(matches: Matches) -> bool:
        seasons = matches.named("season")
        return bool(len(seasons) > 1 and seasons[-1].value - seasons[-2].value > 10)

    seps_surround = partial(chars_surround, " .-/")
    rebulk = Rebulk()
    rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.chain_defaults(chain_breaker=chain_breaker)
    rebulk.defaults(children=True, private_parent=True, formatter={"season": int})

    chain: Any = rebulk.chain()
    chain.regex(r"S(?P<season>\d+)", validate_all=True, validator={"__parent__": seps_surround}).regex(
        r"[ -](?P<season>\d+)", validator=seps_surround
    ).repeater("*")

    matches = rebulk.matches("Some S01-02-03-50-51")
    assert len(matches) == 3
    matches[0].value = 1
    matches[1].value = 2
    matches[2].value = 3


def test_chain_breaker_finds_holes_in_the_whole_string() -> None:
    holes: list[list[str | None]] = []

    def chain_breaker(matches: Matches) -> bool:
        holes.append([hole.raw for hole in matches.holes(seps="-")])
        return False

    rebulk = Rebulk()
    rebulk.chain(chain_breaker=chain_breaker).regex(r"\d").regex(r"-\d")

    assert [match.span for match in rebulk.matches("a1-2b-c")] == [(1, 4)]
    assert holes == [["a", "-2b", "c"], ["a", "b", "c"]]


def test_group_by_match_index_sorts_unordered_input() -> None:
    # groupby only groups consecutive equal keys, so _group_by_match_index must
    # sort by match_index first; otherwise unordered matches split (and overwrite)
    # groups sharing an index.
    matches: list[Match] = []
    for start, match_index in ((0, 2), (5, 0), (10, 1), (15, 2)):
        match = Match(start, start + 1, name="test")
        match.match_index = match_index
        matches.append(match)

    grouped = Chain._group_by_match_index(matches)

    assert sorted(grouped) == [0, 1, 2]
    assert [m.start for m in grouped[0]] == [5]
    assert [m.start for m in grouped[1]] == [10]
    # both match_index=2 matches are kept, in their original relative order
    assert [m.start for m in grouped[2]] == [0, 15]


def test_nested_chain() -> None:
    # A chain whose single part is itself a chain (a then b), matched end to end.
    rebulk = Rebulk()
    nested = rebulk.chain(children=True).chain()
    nested.regex(r"(?P<a>a)").regex(r"(?P<b>b)")

    assert nested.close() is rebulk

    matches = rebulk.matches("ab")

    assert [m.value for m in matches.named("a")] == ["a"]
    assert [m.value for m in matches.named("b")] == ["b"]


def test_nested_chain_refused_match_is_not_emptied() -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        # Fails here rather than looping forever.
        assert len(validated) < 10
        return match.raw != "1"

    rebulk = Rebulk()
    rebulk.chain().chain(validator=validator).regex(r"\d")

    matches = rebulk.matches("1 2")

    assert [(m.value, m.span) for m in matches] == [("2", (2, 3))]
    assert validated == ["1", "2"]


@pytest.mark.parametrize("nested", [False, True])
def test_chain_validator_accepts_match_without_last_children(nested: bool) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain(validator=lambda match: match.raw == "12")
    if nested:
        chain = chain.chain(validator=lambda match: match.raw == "12")
    chain.regex(r"\d").repeater("+")

    matches = rebulk.matches("1234")

    assert [(m.value, m.span) for m in matches] == [("12", (0, 2))]


@pytest.mark.parametrize("nested", [False, True])
def test_chain_validator_is_not_called_on_empty_match(nested: bool) -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return False

    rebulk = Rebulk()
    chain: Any = rebulk.chain(validator=validator)
    if nested:
        chain = chain.chain(validator=validator)
    chain.regex(r"\d").repeater("+")

    assert not rebulk.matches("123")
    assert validated == ["123", "12", "1"]


def _repeated_nested_chain(**kwargs: Any) -> tuple[Rebulk, Any]:
    rebulk = Rebulk()
    outer: Any = rebulk.chain(**kwargs)
    nested = outer.chain()
    outer._chain.parts[-1].repeater("+")
    return rebulk, nested


def test_chain_shortened_by_its_repeated_nested_chain() -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return match.raw == "1"

    rebulk, nested = _repeated_nested_chain(validator=validator)
    nested.regex(r"\d")

    assert [match.span for match in rebulk.matches("123")] == [(0, 1)]
    assert validated == ["123", "12", "1", "23", "2"]


def test_chain_shortened_past_its_optional_last_part() -> None:
    rebulk = Rebulk()
    rebulk.chain(validator=lambda match: match.raw == "a").regex("a").repeater("+").regex("b").repeater("?")

    assert [match.span for match in rebulk.matches("aab")] == [(0, 1), (1, 2)]


@pytest.mark.parametrize(
    ("patterns", "input_string", "kept"),
    [(("a", "b", "c"), "abc", "ab"), (("b", "a"), "ab", "a"), (("a", "b"), "aab", "aa"), (("ab", "abc"), "abc", "ab")],
)
def test_chain_shortened_by_one_match_of_a_part_with_several_patterns(
    patterns: tuple[str, ...], input_string: str, kept: str
) -> None:
    rebulk = Rebulk()
    rebulk.chain(validator=lambda match: match.raw == kept).regex(*patterns).repeater("+")

    assert [match.span for match in rebulk.matches(input_string)] == [(0, len(kept))]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("parts", "input_string", "accepted", "tried", "expected"),
    [
        ([("a", "1"), ("b", "1")], "ab", "a", ["ab"], []),
        ([(r"\d", "{2,}")], "123", "1", ["123", "12"], []),
        ([(r"\d", "{2,}")], "123", "12", ["123", "12"], [(0, 2)]),
        ([(r"\d", "2")], "1234", "1", ["12", "34"], []),
        ([("a", "*"), ("b", "?")], "ab", "a", ["ab", "a", "b"], [(0, 1)]),
        ([("a", "+"), ("b", "{1,2}"), ("c", "?")], "aabbc", "a", ["aabbc", "aabb", "aab"], []),
        (
            [("a", "+"), ("b", "?"), ("c", "*")],
            "aabc",
            "a",
            ["aabc", "aab", "aa", "a", "abc", "ab", "a"],
            [(0, 1), (1, 2)],
        ),
    ],
)
def test_chain_shorter_match_has_the_repetitions_its_repeaters_ask_for(
    parts: list[tuple[str, str]],
    input_string: str,
    accepted: str,
    tried: list[str],
    expected: list[tuple[int, int]],
    nested: bool,
) -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return match.raw == accepted

    rebulk = Rebulk()
    parent: Any = rebulk.chain() if nested else rebulk
    chain = parent.chain(validator=validator)
    for pattern, repeater in parts:
        chain.regex(pattern).repeater(repeater)

    assert [match.span for match in rebulk.matches(input_string)] == expected
    assert validated == tried


def test_chain_shorter_match_keeps_its_required_hidden_part() -> None:
    rebulk = Rebulk()
    chain = rebulk.chain(validator=lambda match: match.raw == "a")
    chain.regex("a").regex("-").hidden().regex("b").repeater("?")

    assert [match.span for match in rebulk.matches("a-b")] == [(0, 1)]

    rebulk = Rebulk()
    chain = rebulk.chain(validator=lambda match: match.raw == "a")
    chain.regex("a").regex("b").repeater("?").regex("-").hidden()

    assert not rebulk.matches("ab-")


def test_chain_shorter_match_counts_the_repetitions_the_validator_of_their_part_refuses() -> None:
    rebulk = Rebulk()
    chain = rebulk.chain(validator=lambda match: len(match) == 1)
    chain.regex(r"\d", validator=lambda match: match.raw != "2").repeater("{2,}")

    assert [match.span for match in rebulk.matches("123")] == [(0, 1)]


@pytest.mark.parametrize(
    ("patterns", "repeater", "input_string", "kept", "expected"),
    [
        (("ab", "a"), "2", "abab", "ab", []),
        (("b", "a"), "{2,}", "abb", "ab", [(0, 2)]),
        (("a", "b"), "{2,}", "aabb", "a", []),
        (("a", "b"), "{2,}", "aabb", "aa", [(0, 2)]),
        (("a", "b"), "{2,}", "aabb", "aab", [(0, 3)]),
    ],
)
def test_chain_shorter_match_counts_the_repetitions_of_a_part_with_several_patterns(
    patterns: tuple[str, ...], repeater: str, input_string: str, kept: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain(validator=lambda match: match.raw == kept).regex(*patterns).repeater(repeater)

    assert [match.span for match in rebulk.matches(input_string)] == expected


def test_chain_shorter_match_counts_the_matches_a_function_returns_in_any_order() -> None:
    rebulk = Rebulk()
    chain = rebulk.chain(validator=lambda match: len(match) == 1)
    chain.functional(lambda string: [(1, 2), (0, 1)] if string == "ab" else None).repeater(2)

    assert not rebulk.matches("ab")


@pytest.mark.parametrize("nested", [False, True])
def test_chain_searches_the_text_left_out_of_a_shortened_match(nested: bool) -> None:
    rebulk = Rebulk()
    parent: Any = rebulk.chain() if nested else rebulk
    parent.chain(validator=lambda match: len(match) == 2).regex(r"\d").repeater("+")

    assert [match.raw for match in rebulk.matches("1234")] == ["12", "34"]


def test_chain_repeats_a_nested_chain_in_the_text_left_out_of_its_shortened_match() -> None:
    rebulk = Rebulk()
    outer: Any = rebulk.chain()
    outer.chain(validator=lambda match: len(match) == 2).regex(r"\d").repeater("+")
    outer._chain.parts[-1].repeater("+")
    outer.string("x")

    assert [match.span for match in rebulk.matches("1234x")] == [(0, 5)]


def test_chain_goes_on_after_the_hidden_match_kept_in_a_shortened_match() -> None:
    rebulk = Rebulk()
    chain = rebulk.chain(validator=lambda match: len(match) == 1)
    chain.regex(r"\d").regex(r"\d").hidden().regex(r"\d").repeater("?")

    assert [match.span for match in rebulk.matches("12345")] == [(0, 1), (2, 3)]


def test_chain_validator_is_called_once_on_each_shorter_match() -> None:
    validated: list[tuple[str | None, int]] = []

    def validator(match: Match) -> bool:
        validated.append((match.raw, len(match.children)))
        return False

    rebulk = Rebulk()
    chain = rebulk.chain(validator=validator)
    chain.regex("a").repeater("+").regex("-").repeater("?").hidden()
    chain.regex("b").repeater("?").regex("c").repeater("?").hidden()

    assert not rebulk.matches("aa-bc")
    assert validated == [("aa-b", 3), ("aa", 2), ("a", 1)]


def test_chain_validator_is_not_called_on_a_shorter_match_before_the_start_its_processor_set() -> None:
    validated: list[str | None] = []

    def processor(match: Match) -> None:
        match.start += 2

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return False

    rebulk = Rebulk()
    rebulk.chain(pre_match_processor=processor, validator=validator).regex(r"\d").repeater("+")

    assert not rebulk.matches("1234")
    assert validated == ["34", "3"]


def test_chain_shortened_match_does_not_keep_the_raw_end_its_processor_set() -> None:
    def processor(match: Match) -> None:
        match.raw_end = match.end

    rebulk = Rebulk()
    rebulk.chain(pre_match_processor=processor, validator=lambda match: match.raw == "12").regex(r"\d").repeater("+")

    assert [(match.span, match.raw) for match in rebulk.matches("123")] == [((0, 2), "12")]


def test_chain_goes_on_after_a_match_refused_with_every_shorter_one() -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return match.raw == "2"

    rebulk = Rebulk()
    rebulk.chain(validator=validator).regex(r"\d").repeater("+")

    assert [match.span for match in rebulk.matches("12 2")] == [(3, 4)]
    assert validated == ["12", "1", "2"]


@pytest.mark.parametrize(("nested", "end"), [(False, 2), (True, 3)])
def test_chain_shortened_match_forgets_what_its_validator_set_on_the_refused_one(nested: bool, end: int) -> None:
    def validator(match: Match) -> bool:
        if len(match.children) == 2:
            return True
        match.raw_end = match.end + 1
        match.start = match.end
        return False

    rebulk = Rebulk()
    parent: Any = rebulk.chain() if nested else rebulk
    parent.chain(validator=validator).regex(r"\d").repeater("+")
    if nested:
        parent.string("3")

    assert [(match.span, match.raw_end) for match in rebulk.matches("123")] == [((0, end), end)]


def _trim_dash(match: Match) -> bool:
    if match.raw and match.raw.endswith("-"):
        match.raw_end = match.end
        match.end -= 1
    return True


@pytest.mark.parametrize(
    ("patterns", "input_string", "expected"),
    [
        (("b-", "a"), "ab-c", [(0, 4)]),
        (("a", "b-"), "ab-c", [(0, 4)]),
        (("a-", "b"), "a-bc", [(0, 4)]),
        (("b-", "b"), "b-c", [(0, 3)]),
        (("b", "b-"), "b-c", [(0, 3)]),
    ],
)
def test_nested_chain_goes_on_after_the_text_of_the_pattern_that_ends_it(
    patterns: tuple[str, ...], input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(*patterns, validator=_trim_dash).repeater("+")
    outer.string("c")

    assert [match.span for match in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize(
    ("patterns", "expected"), [(("b-", "a-"), [(2, 5)]), (("a-b-", "a-"), [(0, 5)]), (("a-b-", "a"), [(0, 5)])]
)
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("shortened", [False, True])
def test_nested_chain_goes_on_from_the_same_position_whatever_the_order_of_its_patterns(
    patterns: tuple[str, ...], expected: list[tuple[int, int]], reverse: bool, shortened: bool
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    nested = outer.chain(validator=lambda match: match.end < 4)
    nested.regex(*(reversed(patterns) if reverse else patterns), validator=_trim_dash)
    if shortened:
        nested.regex("b-c").repeater("?")
    outer.string("c")

    assert [match.span for match in rebulk.matches("a-b-c")] == expected


@pytest.mark.parametrize("patterns", [("a-b-", "a-"), ("a-", "a-b-")])
def test_nested_chain_goes_on_after_the_furthest_pattern_of_its_last_repetition(patterns: tuple[str, str]) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(*patterns, validator=_trim_dash).repeater("+")
    outer.string("c")

    assert [match.span for match in rebulk.matches("a-a-b-c")] == [(0, 7)]


def _return_new_match(match: Match) -> Match:
    new_match = Match(match.start, match.end, input_string=match.input_string)
    new_match.children = match.children
    return new_match


def _copy_children(match: Match) -> None:
    match.children = Matches([copy.copy(child) for child in match.children], match.input_string)


@pytest.mark.parametrize("processor", [_return_new_match, _copy_children, copy.copy, copy.deepcopy, lambda match: None])
def test_chain_is_shortened_whatever_its_processor_returns(processor: Callable[[Match], Any]) -> None:
    rebulk = Rebulk()
    chain = rebulk.chain(pre_match_processor=processor, validator=lambda match: match.end - match.start == 2)
    chain.regex(r"\d").repeater("+")

    assert [match.span for match in rebulk.matches("1234")] == [(0, 2), (2, 4)]


def test_chain_processor_is_given_each_shorter_match() -> None:
    def processor(match: Match) -> None:
        match.end -= 1

    rebulk = Rebulk()
    chain = rebulk.chain(pre_match_processor=processor, validator=lambda match: len(match) < 3)
    chain.regex(r"\d-").repeater("+")

    assert [match.span for match in rebulk.matches("1-2-3-")] == [(0, 1), (2, 3), (4, 5)]


def _trim_children(match: Match) -> None:
    for child in match.children:
        child.end -= 1


def _tag_children(match: Match) -> None:
    for child in match.children:
        child.tags.append("given")


def _add_child_to_children(match: Match) -> None:
    for child in match.children:
        child.children.append(Match(child.start, child.end, input_string=child.input_string))


def _pop_first_nested_child(match: Match) -> None:
    next(child for child in match.children if child.children).children.pop()


@pytest.mark.parametrize(
    ("processor", "expected"),
    [
        (_trim_children, ((0, 2), [((0, 1), [], 0)])),
        (_tag_children, ((0, 2), [((0, 2), ["given"], 0)])),
        (_add_child_to_children, ((0, 2), [((0, 2), [], 1)])),
        (None, ((0, 2), [((0, 2), [], 0)])),
    ],
)
@pytest.mark.parametrize("validated", [False, True])
def test_chain_shorter_match_does_not_keep_the_changes_made_to_its_children(
    processor: Callable[[Match], None] | None, expected: tuple[Any, ...], validated: bool
) -> None:
    def validator(match: Match) -> bool:
        if validated and processor:
            processor(match)
        return len(match.children) == 1

    rebulk = Rebulk()
    chain = rebulk.chain(pre_match_processor=None if validated else processor, validator=validator)
    chain.regex(r"\d-").repeater("+")

    match = rebulk.matches("1-2-3-")[0]
    assert (match.span, [(child.span, child.tags, len(child.children)) for child in match.children]) == expected


def test_chain_shorter_match_gets_back_the_children_removed_from_its_nested_chain() -> None:
    rebulk, nested = _repeated_nested_chain(
        pre_match_processor=_pop_first_nested_child, validator=lambda match: len(match) == 2
    )
    nested.regex("a").regex("b").repeater("+")

    match = rebulk.matches("ababab")[0]
    assert (match.span, [child.raw for child in match.children[-1].children]) == ((0, 2), ["a"])


def test_chain_shorter_match_does_not_get_back_the_children_its_nested_chain_emptied() -> None:
    def validator(match: Match) -> bool:
        return not any(child.children for child in match.children) and len(match) == 2

    rebulk = Rebulk()
    outer: Any = rebulk.chain(validator=validator)
    nested = outer.chain(post_match_processor=lambda match: match.children.clear())
    nested.regex(r"\d").repeater("{1,2}")
    outer.string("x").repeater("*")

    assert [match.span for match in rebulk.matches("12xx")] == [(0, 2)]


@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        ("12-x", []),
        ("12-x 1-x", [(5, 8), (5, 6), (6, 7), (5, 7), (7, 8)]),
    ],
)
def test_chain_is_refused_with_the_match_of_its_nested_chain(
    input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    outer: Any = rebulk.chain(every=True, validator={"__children__": lambda match: len(match) <= 2})
    outer.chain().regex(r"\d").repeater("+").regex("-").repeater("?")
    outer.string("x")

    assert [match.span for match in rebulk.matches(input_string)] == expected


def test_nested_chain_refused_by_its_own_validator_is_shortened_before_its_outer_chain_validates_it() -> None:
    rebulk = Rebulk()
    outer: Any = rebulk.chain(every=True, validator={"__children__": lambda match: len(match) <= 2})
    outer.chain(validator=lambda match: len(match) <= 2).regex(r"\d").repeater("+")
    outer.string("3")

    assert [match.span for match in rebulk.matches("123")] == [(0, 3), (0, 1), (1, 2), (0, 2), (2, 3)]


def test_chain_match_shares_its_children_with_its_copies() -> None:
    def validator(match: Match) -> bool:
        copy.copy(match).children.append(Match(*match.span, name="added", input_string=match.input_string))
        return len(match) == 1

    rebulk = Rebulk()
    rebulk.chain(validator=validator).regex(r"\d", name="digit").repeater("+")

    assert [child.name for child in rebulk.matches("12")[0].children] == ["digit", "added"]


def test_chain_shortened_match_does_not_keep_the_tags_its_validator_added() -> None:
    def validator(match: Match) -> bool:
        match.tags.append(f"length{len(match)}")
        return len(match) == 1

    rebulk = Rebulk()
    rebulk.chain(validator=validator, tags=["number"]).regex(r"\d").repeater("+")

    assert [match.tags for match in rebulk.matches("12")] == [["number", "length1"], ["number", "length1"]]


def _read_children_and_copy(match: Match) -> Match:
    assert match.children
    return copy.copy(match)


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor"])
@pytest.mark.parametrize("copy_match", [copy.copy, copy.deepcopy, _read_children_and_copy])
def test_nested_chain_keeps_its_children_when_its_processor_returns_a_copy(
    processor: str, copy_match: Callable[[Match], Match]
) -> None:
    def results(**kwargs: Any) -> list[tuple[int, int]]:
        rebulk = Rebulk()
        outer: Any = rebulk.chain(every=True)
        outer.chain(every=True, **kwargs).regex(r"\d").repeater("+")
        outer.string("x").repeater("?")
        return [match.span for match in rebulk.matches("12x")]

    assert results(**{processor: copy_match}) == results() == [(0, 3), (0, 1), (1, 2), (0, 2), (2, 3)]


@pytest.mark.parametrize("copy_match", [copy.copy, copy.deepcopy, _read_children_and_copy])
def test_nested_chain_shortened_after_a_copy_keeps_its_children(copy_match: Callable[[Match], Match]) -> None:
    rebulk = Rebulk()
    outer: Any = rebulk.chain(every=True)
    outer.chain(every=True, pre_match_processor=copy_match, validator=lambda match: len(match) <= 2).regex(
        r"\d"
    ).repeater("+")
    outer.string("3").repeater("?")

    assert [match.span for match in rebulk.matches("123")] == [(0, 3), (0, 1), (1, 2), (0, 2), (2, 3)]


def test_child_attached_elsewhere_by_a_processor_keeps_its_parent() -> None:
    other = Match(0, 1)

    def processor(match: Match) -> Match:
        match.children[0].parent = other
        return copy.copy(match)

    match = Rebulk().regex(r"(\d)(\d)", every=True, post_match_processor=processor).matches("12")[0]

    assert [child.parent for child in match.children] == [other, match]


def _read_children_of_the_original_after_copy(match: Match) -> Match:
    copied = copy.copy(match)
    assert match.children
    return copied


def _copy_the_whole_match_only(match: Match) -> Match:
    return copy.copy(match) if len(match) == 3 else match


@pytest.mark.parametrize(
    "copy_match",
    [
        copy.copy,
        copy.deepcopy,
        _read_children_and_copy,
        _read_children_of_the_original_after_copy,
        _copy_the_whole_match_only,
    ],
)
@pytest.mark.parametrize("length", [3, 2, 1])
def test_chain_validator_sees_the_copy_of_its_processor_as_the_parent_of_the_children(
    copy_match: Callable[[Match], Match], length: int
) -> None:
    seen: list[tuple[int, bool]] = []

    def validator(match: Match) -> bool:
        seen.append((len(match), all(child.parent is match for child in match.children)))
        return len(match) == length

    rebulk = Rebulk()
    rebulk.chain(pre_match_processor=copy_match, validator=validator).regex(r"\d").repeater("+")
    match = rebulk.matches("123")[0]

    assert seen[: 4 - length] == [(seen_length, True) for seen_length in range(3, length - 1, -1)]
    assert [child.parent for child in match.children] == [match] * length


def _wrap(match: Match, copied: bool = False) -> Match:
    wrapper = copy.copy(match) if copied else Match(*match.span, input_string=match.input_string)
    wrapper.children = Matches([match], match.input_string)
    match.parent = wrapper
    return wrapper


@pytest.mark.parametrize(
    ("processor", "depths"),
    [
        (lambda match: match.children[-1], [1, 2]),
        (lambda match: match.children[0], [2]),
        (_wrap, [0, 1, 2, 3]),
        (partial(_wrap, copied=True), [0, 1, 2, 3]),
        (copy.copy, [0, 1, 2]),
        (_return_new_match, [0, 1, 2]),
    ],
)
def test_chain_children_only_change_parent_for_a_match_that_holds_them(
    processor: Callable[[Match], Match], depths: list[int]
) -> None:
    def lineage(match: Match) -> Iterator[Match]:
        yield match
        for child in match.children:
            if child.parent is match:
                yield from lineage(child)

    def depth(match: Match) -> int:
        ancestors = 0
        while match.parent and ancestors < 10:
            match = match.parent
            ancestors += 1
        return ancestors

    rebulk = Rebulk()
    rebulk.chain(pre_match_processor=processor).chain().regex(r"\d")
    match = rebulk._patterns[0].matches("1")[0]

    assert [depth(match) for match in lineage(match)] == depths


def test_chain_children_removed_by_a_processor_keep_their_parent() -> None:
    removed: list[Match] = []

    def processor(match: Match) -> Match:
        copied = copy.copy(match)
        removed.extend(match.children)
        match.children.clear()
        return copied

    rebulk = Rebulk()
    rebulk.chain(pre_match_processor=processor).regex(r"\d").repeater("+")
    match = rebulk.matches("12")[0]

    assert not match.children
    assert len(removed) == 2
    assert all(child.parent and child.parent is not match for child in removed)


def test_chain_match_stays_the_parent_of_its_children_read_from_a_copy() -> None:
    copies: list[Match] = []

    def validator(match: Match) -> bool:
        copies.append(copy.copy(match))
        return bool(copies[-1].children)

    rebulk = Rebulk()
    rebulk.chain(validator=validator).regex(r"\d").repeater("+")
    match = rebulk.matches("12")[0]

    assert all(child.parent is match for child in match.children)


def _count_shortening_work(length: int, kept: int) -> tuple[int, int]:
    validated = 0
    work = 0

    def count(owner: type, name: str) -> None:
        method = getattr(owner, name)

        def counted(*args: Any) -> Any:
            nonlocal work
            work += 1
            return method(*args)

        monkeypatch.setattr(owner, name, counted)

    def validator(match: Match) -> bool:
        nonlocal validated
        validated += 1
        return len(match) == kept

    rebulk = Rebulk()
    chain = rebulk.chain(validator=validator).regex(r"\d").repeater("+")
    with pytest.MonkeyPatch.context() as monkeypatch:
        count(Matches, "_add_match")
        count(_BuiltState, "__init__")
        count(_BuiltState, "restore")
        found = chain._chain.matches("1" * length)

    assert len(found) == (length if kept else 0)
    return validated, work


def test_chain_shortens_its_match_without_reading_its_children() -> None:
    assert _count_shortening_work(40, 0) == (40, 0)
    # The only children read are the ones of the matches found.
    assert _count_shortening_work(40, 1) == (40 * 41 / 2, 40 * 2)


def _count_copied_matches(length: int, **kwargs: Any) -> int:
    copied = 0

    class CountingList(list[Match]):
        def __iter__(self) -> Iterator[Match]:
            nonlocal copied
            copied += len(self)
            return super().__iter__()

        def __add__(self, other: Any) -> Any:
            nonlocal copied
            copied += len(self) + len(other)
            return super().__add__(other)

    class CountingChain(Chain):
        def _to_next_chain_part(self, *args: Any) -> int:
            arguments = list(args)
            current_chain_matches = arguments[-2]
            arguments[-2] = counting = CountingList(current_chain_matches)
            offset = super()._to_next_chain_part(*arguments)
            current_chain_matches[:] = list.copy(counting)
            return offset

    chain = CountingChain(**kwargs)
    chain.parts = Rebulk().chain().regex(r"\d").repeater("+")._chain.parts
    (match,) = chain.matches("1" * length)
    assert len(match.children) == length
    return copied


def test_repeated_chain_part_copies_its_matches_in_proportion_to_its_repetitions() -> None:
    assert _count_copied_matches(200) <= 2 * _count_copied_matches(100)
    assert _count_copied_matches(100, chain_breaker=lambda matches: False) == 100 * 101 / 2


def test_chain_breaker_is_given_the_matches_of_each_repetition() -> None:
    given: list[Matches] = []

    def chain_breaker(matches: Matches) -> bool:
        given.append(matches)
        return matches[-1].raw == "3"

    rebulk = Rebulk()
    rebulk.chain(chain_breaker=chain_breaker).string("a").regex(r"\d").repeater("+")

    assert [match.span for match in rebulk.matches("a1234")] == [(0, 5)]
    assert [[match.raw for match in matches] for matches in given] == [
        ["a"],
        ["a", "1"],
        ["a", "1", "2"],
        ["a", "1", "2", "3"],
        ["a", "1", "2", "4"],
    ]


def _count_indexed_matches(monkeypatch: pytest.MonkeyPatch, length: int, breaker: Any) -> int:
    indexed = 0
    add_match = Matches._add_match

    def counting_add_match(self: Matches, match: Match) -> None:
        nonlocal indexed
        indexed += 1
        add_match(self, match)

    def read_name(self: Match) -> str | None:
        nonlocal indexed
        indexed += 1
        return cast("str | None", self.__dict__["name"])

    def write_name(self: Match, name: str | None) -> None:
        self.__dict__["name"] = name

    rebulk = Rebulk()
    rebulk.chain(chain_breaker=breaker, children=True).regex(r"(?P<digit>\d)", tags=["tag"]).repeater("+")
    with monkeypatch.context() as patch:
        patch.setattr(Matches, "_add_match", counting_add_match)
        patch.setattr(Match, "name", property(read_name, write_name), raising=False)
        assert rebulk.matches("12" * (length // 2))
    return indexed


@pytest.mark.parametrize(
    "breaker",
    [
        lambda matches: False,
        lambda matches: matches[-1].raw == "2",
        lambda matches: len(matches.named("digit")) > 1 and matches.named("digit")[-1].raw == "2",
        lambda matches: matches.tagged("tag")[-1].raw == "2",
    ],
    ids=["never", "last", "named", "tagged"],
)
def test_chain_breaker_indexes_the_matches_in_proportion_to_the_repetitions(
    monkeypatch: pytest.MonkeyPatch, breaker: Any
) -> None:
    indexed = _count_indexed_matches(monkeypatch, 100, breaker)

    assert indexed > 0
    assert _count_indexed_matches(monkeypatch, 200, breaker) <= 2.1 * indexed


def test_chain_breaker_is_given_a_sequence_of_its_own() -> None:
    given: list[tuple[list[str | None], ...]] = []

    def chain_breaker(matches: Matches) -> bool:
        lookups = (list(matches), matches.named("digit"), matches.tagged("tag"), matches.range(0, 9))
        given.append(tuple([match.raw for match in found] for found in lookups))
        refused = matches[-1].raw == "3"
        del matches[:]
        return refused

    rebulk = Rebulk()
    chain: Any = rebulk.chain(chain_breaker=chain_breaker)
    chain.regex("a", name="letter").regex(r"\d", name="digit", tags=["tag"]).repeater("+").regex("z", name="letter")

    (found,) = rebulk.matches("a1234z")
    assert [match.raw for match in found.children] == ["a", "1", "2", "4", "z"]
    assert given == [
        (["a"], [], [], ["a"]),
        *(
            (["a", *digits], digits, digits, ["a", *digits])
            for digits in (["1"], ["1", "2"], ["1", "2", "3"], ["1", "2", "4"])
        ),
        (["a", "1", "2", "4", "z"], ["1", "2", "4"], ["1", "2", "4"], ["a", "1", "2", "4", "z"]),
    ]


def _count_chain_calls(length: int, nested: bool) -> tuple[int, int, int]:
    formatted = 0
    validated = 0

    def formatter(value: str) -> int:
        nonlocal formatted
        formatted += 1
        return int(value)

    def validator(match: Match) -> bool:
        nonlocal validated
        validated += 1
        return bool(match.value is not None)

    rebulk = Rebulk().defaults(children=True, formatter=formatter, validator=validator)
    chain: Any = rebulk.chain()
    if nested:
        chain = chain.chain()
    chain.regex(r"(?P<episode>\d{2})").regex(r"v(?P<version>\d+)").repeater("?")

    matches = rebulk.matches("1" * length)
    return len(matches), formatted, validated


@pytest.mark.parametrize("nested", [False, True])
def test_chain_calls_grow_with_its_matches(nested: bool) -> None:
    kept, formatted, validated = _count_chain_calls(100, nested)
    assert kept == 50

    assert _count_chain_calls(400, nested) == (4 * kept, 4 * formatted, 4 * validated)


@pytest.mark.parametrize(
    ("repeater", "expected"),
    [
        ("?", [("a1", ["1"]), ("a", [])]),
        ("*", [("a123", ["1", "2", "3"]), ("a", [])]),
        ("+", [("a123", ["1", "2", "3"])]),
        ("{2,2}", [("a12", ["1", "2"])]),
        ("{0,2}", [("a12", ["1", "2"]), ("a", [])]),
        ("{4,}", []),
    ],
)
def test_chain_part_stops_at_its_repeater(repeater: str, expected: list[tuple[str, list[str]]]) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"(?P<digit>\d)", children=True).repeater(repeater)

    matches = rebulk.matches("a123 4 a 5")

    assert [(m.raw, [c.value for c in m.children.named("digit")]) for m in matches] == expected


def test_chain_part_never_gives_back_the_text_it_took() -> None:
    repeated = Rebulk().chain().regex(r"\d").repeater("+").regex(r"\dx").close()
    optional = Rebulk().chain().string("a").repeater("?").string("ab").close()
    quantified = Rebulk().chain().regex(r"\d+").regex(r"\dx").close()
    lookahead = Rebulk().chain().regex(r"\d(?!x)").repeater("+").regex(r"\dx").close()
    single_regex = Rebulk().chain().regex(r"\d+\dx").close()

    assert [m.span for m in repeated.matches("12x")] == []
    assert [m.span for m in optional.matches("ab")] == []
    assert [m.span for m in quantified.matches("12x")] == []
    assert [m.span for m in lookahead.matches("12x")] == [(0, 3)]
    assert [m.span for m in single_regex.matches("12x")] == [(0, 3)]


def test_chain_part_with_several_patterns() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").string("1", "2", name="digit").repeater("+")

    assert [(m.raw, [c.value for c in m.children.named("digit")]) for m in rebulk.matches("a12")] == [
        ("a12", ["1", "2"])
    ]


@pytest.mark.parametrize("options", [{}, {"post_processor": lambda matches, pattern: matches}])
@pytest.mark.parametrize(
    ("patterns", "repeater", "input_string", "expected"),
    [
        (("1", "2"), 2, "a12", [(0, 3)]),
        (("1", "2"), 2, "a1", []),
        (("1", "2"), 2, "a1122", [(0, 3)]),
        (("1", "2"), "{,3}", "a1122", [(0, 4)]),
        (("1", "2"), "+", "a21", [(0, 3)]),
        (("1", "2"), "+", "a1212", [(0, 5)]),
        (("1", "2"), "+", "a1-2", [(0, 2)]),
        (("1", "2"), None, "a12", [(0, 2)]),
        (("1", "2"), None, "a21", [(0, 2)]),
        (("1", "2"), "{1,2}", "a12", [(0, 3)]),
        (("12", "1"), 2, "a12", []),
        (("12", "2"), "+", "a1222", [(0, 5)]),
        (("121", "21", "12"), "+", "a1212", [(0, 5)]),
        (("121", "12"), "+", "a12121", [(0, 6)]),
    ],
)
def test_chain_part_with_several_patterns_counts_its_repetitions(
    patterns: tuple[str, ...],
    repeater: int | str | None,
    input_string: str,
    expected: list[tuple[int, int]],
    options: dict[str, Any],
) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("a").string(*patterns, **options)
    if repeater is not None:
        part.repeater(repeater)

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_chain_part_with_several_patterns_searches_again_the_text_inside_a_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").string("121", "12", name="digits").repeater("+").string("x")

    (match,) = rebulk.matches("a12121x a1212x")
    assert match.span == (8, 14)
    assert [m.span for m in match.children.named("digits")] == [(9, 12), (9, 11), (11, 13)]


@pytest.mark.parametrize(
    ("patterns", "repeater", "input_string", "expected"),
    [
        ((r"-\d", "-"), None, "-1", [(1, 2)]),
        ((r"-\d", "-"), 2, "-1", []),
        ((r"-\d", "-"), "+", "-1-2", [(1, 2), (3, 4)]),
        (("-", r"-\d"), "+", "-1-2", [(1, 4)]),
        ((r"-\d", r"\d"), "+", "-12", [(1, 3)]),
    ],
)
def test_chain_part_with_several_patterns_takes_once_a_match_whose_validator_moves_its_start(
    patterns: tuple[str, str], repeater: int | str | None, input_string: str, expected: list[tuple[int, int]]
) -> None:
    def skip_dash(match: Match) -> bool:
        if len(match) > 1:
            match.start += 1
        return match.raw != "-"

    rebulk = Rebulk()
    part = rebulk.chain().regex(*patterns, validator=skip_dash)
    if repeater is not None:
        part.repeater(repeater)

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_chain_part_with_several_functions_takes_their_matches_in_the_order_of_the_string() -> None:
    def ones(string: str) -> list[tuple[int, int]]:
        return [(m.start(), m.end()) for m in re.finditer("1", string)][::-1]

    def twos(string: str) -> list[tuple[int, int]]:
        return [span for m in re.finditer("2", string) for span in (m.span(), (m.start(), m.end() + 1))]

    rebulk = Rebulk()
    rebulk.chain().string("a").functional(ones, twos, name="digit").repeater(3)

    (match,) = rebulk.matches("a1231")
    assert [m.span for m in match.children.named("digit")] == [(1, 2), (2, 3), (2, 4), (4, 5)]


def test_chain_part_refuses_its_first_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"\d", name="digit", validator=lambda match: match.value != "1").repeater("*")

    assert [(m.raw, [c.value for c in m.children.named("digit")]) for m in rebulk.matches("a123 a231")] == [
        ("a", []),
        ("a23", ["2", "3"]),
    ]


def test_chain_part_post_processor_gets_every_match() -> None:
    received: list[list[Any]] = []

    def post_processor(matches: list[Match], pattern: Any) -> list[Match]:
        received.append([match.value for match in matches])
        return matches

    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"\d", name="digit", post_processor=post_processor)

    assert [m.raw for m in rebulk.matches("a12 3")] == ["a1"]
    assert received[0] == ["1", "2", "3"]


_PROCESSORS = ["pre_match_processor", "post_match_processor", "post_processor"]


def _replacing_processor(processor: str, start: int = 0, end: int = 0) -> dict[str, Any]:
    def replace(match: Match) -> Match:
        return _moved_match(match, start, end)

    def replace_all(matches: list[Match], pattern: Any) -> list[Match]:
        return [replace(match) for match in matches]

    return {processor: replace_all if processor == "post_processor" else replace}


@pytest.mark.parametrize("processor", _PROCESSORS)
def test_chain_part_processor_returns_a_new_match(processor: str) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"\d", **_replacing_processor(processor)).string("b").repeater("?")

    assert [(m.raw, [c.value for c in m.children.named("digit")]) for m in rebulk.matches("a12b")] == [("a1", ["1"])]


@pytest.mark.parametrize("processor", _PROCESSORS)
def test_chain_validator_gets_each_shorter_match_when_a_processor_returns_new_matches(processor: str) -> None:
    validated: list[str | None] = []

    def validator(match: Match) -> bool:
        validated.append(match.raw)
        return len(match) == 2

    rebulk = Rebulk()
    rebulk.chain(validator=validator).regex(r"\d", **_replacing_processor(processor)).repeater("+")

    assert [(m.raw, [c.raw for c in m.children]) for m in rebulk.matches("1234")] == [
        ("12", ["1", "2"]),
        ("34", ["3", "4"]),
    ]
    assert validated == ["1234", "123", "12", "34"]


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor"])
def test_chain_part_processor_returns_a_new_match_with_new_children(processor: str) -> None:
    def replace(match: Match) -> Match:
        new_match = _moved_match(match, 0, 0)
        new_match.children.append(Match(match.start, match.start + 1, input_string=match.input_string))
        return new_match

    rebulk = Rebulk()
    options: dict[str, Any] = {processor: replace}
    rebulk.chain().regex(r"\d-", children=True, **options).repeater(2)

    assert [[c.raw for c in m.children] for m in rebulk.matches("1-2-3-")] == [["1", "2"]]


@pytest.mark.parametrize("processor", _PROCESSORS)
def test_chain_part_gives_back_the_text_cut_off_a_new_match(processor: str) -> None:
    def cut_dash(match: Match) -> bool:
        match.end -= str(match.raw).endswith("-")
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d-?", validator=cut_dash, **_replacing_processor(processor)).string("-").string("x")

    assert [m.raw for m in rebulk.matches("1-x")] == ["1-x"]


@pytest.mark.parametrize("processor", _PROCESSORS)
def test_chain_part_goes_on_after_a_new_match_its_validator_emptied(processor: str) -> None:
    def empty_dash(match: Match) -> bool:
        if match.raw == "-":
            match.end = match.start
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d|-", validator=empty_dash, **_replacing_processor(processor)).repeater("+")

    assert [m.raw for m in rebulk.matches("1-2")] == ["1-2"]


def test_chain_part_goes_on_after_a_shorter_match_its_validator_emptied() -> None:
    def empty_two(match: Match) -> bool:
        if match.raw == "2":
            match.end = match.start
        return True

    rebulk = Rebulk()
    options = _replacing_processor("pre_match_processor", 0, -1)
    rebulk.chain().regex(r"\d-", validator=empty_two, **options).repeater("+")

    assert [[c.raw for c in m.children] for m in rebulk.matches("1-2-3-")] == [["1", "3"]]


@pytest.mark.parametrize("repeater", [1, 2, 3, "+"])
@pytest.mark.parametrize("input_string", ["12-3-", "123", "1-2-"])
def test_chain_part_post_processor_copies_the_matches_of_several_patterns(
    input_string: str, repeater: int | str
) -> None:
    def copy_all(matches: list[Match], pattern: Any) -> list[Match]:
        return [copy.copy(match) for match in matches]

    def results(**options: Any) -> list[tuple[str | None, list[str | None]]]:
        rebulk = Rebulk()
        rebulk.chain().regex(r"\d", r"\d-", **options).repeater(repeater)
        return [(m.raw, [c.raw for c in m.children]) for m in rebulk.matches(input_string)]

    assert results(post_processor=copy_all) == results()


@pytest.mark.parametrize(
    ("pattern", "moves", "cut", "input_string", "expected"),
    [
        ("c", (-2, 0), 2, "abcd", ["a"]),
        (r"\d", (0, 2), 1, "1-2", ["1-", "2"]),
        (r"\d--", (0, -1), 1, "1--2--", ["1", "2"]),
        (r"\d--", (0, 0), 1, "1--2--", ["1-", "2-"]),
    ],
)
def test_chain_part_goes_on_from_its_own_text_after_a_moved_match_was_cut(
    pattern: str, moves: tuple[int, int], cut: int, input_string: str, expected: list[str]
) -> None:
    def cut_end(match: Match) -> bool:
        match.end -= cut
        return True

    rebulk = Rebulk()
    options = _replacing_processor("pre_match_processor", *moves)
    rebulk.chain().regex(pattern, validator=cut_end, **options).repeater("+")

    assert [m.raw for m in rebulk.matches(input_string)] == expected


def test_chain_part_goes_on_from_its_own_text_after_a_longer_match_was_emptied() -> None:
    def empty_first(match: Match) -> bool:
        if match.start == 0:
            match.end = match.start
        return True

    rebulk = Rebulk()
    options = _replacing_processor("pre_match_processor", 0, 1)
    rebulk.chain().regex(r"\d", validator=empty_first, **options).string("-").repeater("?")

    assert [m.raw for m in rebulk.matches("1-2")] == ["-", "2"]


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor"])
@pytest.mark.parametrize(("input_string", "expected"), [("a1", ["a"]), ("1a", ["1", "a"]), ("a", ["a"]), ("1", ["1"])])
def test_chain_drops_a_moved_match_with_its_own_repetition(
    processor: str, input_string: str, expected: list[str]
) -> None:
    def widen(match: Match) -> Match:
        return _moved_match(match, -match.start, 0) if match.raw == "1" else match

    rebulk = Rebulk()
    options: dict[str, Any] = {processor: widen}
    rebulk.chain(validator=lambda match: len(match) == 1).regex(r"\d", "[a-z]", **options).repeater("+")

    assert [m.raw for m in rebulk.matches(input_string)] == expected


def test_chain_part_post_processor_returns_none() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex("1", "2", post_processor=lambda matches, pattern: None).string("-")

    assert not rebulk.matches("1")
    assert [m.span for m in rebulk.matches("1-")] == [(1, 2)]


def test_chain_part_post_processor_may_be_a_generator() -> None:
    def generate(matches: list[Match], pattern: Any) -> Iterator[Match]:
        yield from matches

    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"\d", post_processor=generate).repeater("?")

    assert [m.raw for m in rebulk.matches("ab")] == ["a"]
    assert [m.raw for m in rebulk.matches("a1")] == ["a1"]


def test_chain_part_post_processor_copies_the_new_matches_of_a_match_processor() -> None:
    def copy_all(matches: list[Match], pattern: Any) -> list[Match]:
        return [copy.copy(match) for match in matches]

    rebulk = Rebulk()
    options = _replacing_processor("pre_match_processor", -1, 0)
    rebulk.chain().string("a").regex(r"\d", post_processor=copy_all, **options)

    assert [[c.raw for c in m.children] for m in rebulk.matches("a12")] == [["a", "a1"]]


@pytest.mark.parametrize("processor", _PROCESSORS)
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("repeater", "expected"),
    [("+", ["123", "45", "6"]), (2, ["12", "45"]), ("{3,}", ["123"])],
)
def test_repeated_chain_part_processor_returns_a_new_match(
    repeater: int | str, expected: list[str], nested: bool, processor: str
) -> None:
    options = _replacing_processor(processor)
    rebulk = Rebulk()
    chain = rebulk.chain()
    if nested:
        chain.chain(**options).regex(r"\d")
        chain._chain.parts[0].repeater(repeater)
    else:
        chain.regex(r"\d", **options).repeater(repeater)

    matches = rebulk.matches("123 45 6")
    assert [m.raw for m in matches] == expected
    assert [[c.value for c in m.children.named("digit")] for m in matches] == [list(raw) for raw in expected]


def _moved_match(match: Match, start: int, end: int) -> Match:
    return Match(match.start + start, match.end + end, name="digit", input_string=match.input_string)


def _copied_match(match: Match, start: int, end: int) -> Match:
    copied = copy.copy(match)
    copied.start += start
    copied.end += end
    return copied


@pytest.mark.parametrize("processor", _PROCESSORS)
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("moves", "repeater", "following", "input_string", "expected"),
    [
        ((0, -1), "+", None, "1-2-3-", [("1-2-3", ["1", "2", "3"])]),
        ((0, -1), 2, None, "1-2-3-", [("1-2", ["1", "2"])]),
        ((0, -1), "{3,}", None, "1-2-3-", [("1-2-3", ["1", "2", "3"])]),
        ((0, -1), 2, "x", "1-2-x", [("1-2-x", ["1", "2"])]),
        ((0, -1), "+", None, "1-2- 3-4-", [("1-2", ["1", "2"]), ("3-4", ["3", "4"])]),
        ((0, -1), "{3,}", None, "1-2- 3-4-", []),
        ((1, 0), 2, "x", "1-2-x", [("-2-x", ["-", "-"])]),
        ((1, 1), "+", None, "1-2-3- ", [("-2-3- ", ["-2", "-3", "- "])]),
        ((0, 1), "+", None, "1-2-3- ", [("1-2-3- ", ["1-2", "2-3", "3- "])]),
        ((0, 1), 2, None, "1- 2- ", []),
        ((0, 1), "+", None, "1- 2- ", [("1- ", ["1- "]), ("2- ", ["2- "])]),
    ],
)
def test_repeated_chain_part_goes_on_after_the_match_its_processor_replaced(
    moves: tuple[int, int],
    repeater: int | str,
    following: str | None,
    input_string: str,
    expected: list[tuple[str, list[str]]],
    nested: bool,
    processor: str,
) -> None:
    options = _replacing_processor(processor, *moves)
    rebulk = Rebulk()
    chain = rebulk.chain()
    if nested:
        chain.chain(**options).regex(r"\d-")
        chain._chain.parts[0].repeater(repeater)
    else:
        chain.regex(r"\d-", **options).repeater(repeater)
    if following:
        chain.string(following)

    matches = rebulk.matches(input_string)
    assert [(m.raw, [c.raw for c in m.children.named("digit")]) for m in matches] == expected


@pytest.mark.parametrize("make", [_moved_match, _copied_match])
@pytest.mark.parametrize(
    ("sizes", "repeater", "input_string", "expected"),
    [
        ([2, 2], "+", "1-2-3-4-", [["1-2-", "3-4-"]]),
        ([1, 2, 1], "+", "1-2-3-4-", [["1-", "2-3-", "4-"]]),
        ([4], "+", "1-2-3-4-", [["1-2-3-4-"]]),
        ([2, 2], 2, "1-2-3-4-", [["1-2-"], ["3-4-"]]),
        ([2, 1], "+", "1-2- 3-", [["1-2-"], ["3-"]]),
        ([1, 2], "+", "1- 2-3-", [["1-"], ["2-3-"]]),
    ],
)
def test_repeated_chain_part_post_processor_merges_matches(
    sizes: list[int],
    repeater: int | str,
    input_string: str,
    expected: list[list[str]],
    make: Callable[[Match, int, int], Match],
) -> None:
    bounds = [(sum(sizes[:i]), sum(sizes[: i + 1]) - 1) for i in range(len(sizes))]
    starts = [index for index, char in enumerate(input_string) if char.isdigit()]
    merged = {starts[first]: starts[last] + 2 for first, last in bounds}

    def merge(matches: list[Match], pattern: Any) -> list[Match]:
        return [make(match, 0, merged[match.start] - match.end) for match in matches if match.start in merged]

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d-", post_processor=merge).repeater(repeater)

    assert [[c.raw for c in m.children] for m in rebulk.matches(input_string)] == expected


def test_repeated_chain_part_goes_on_after_a_copy_of_a_shorter_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(
        r"\d-", pre_match_processor=lambda match: _moved_match(match, 0, -1), post_match_processor=copy.copy
    ).repeater(2)

    assert [m.raw for m in rebulk.matches("1-2-3-")] == ["1-2"]


def test_chain_part_repeats_from_its_first_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", name="digit").repeater("+")

    assert [m.raw for m in rebulk.matches("ab123 45")] == ["123", "45"]


def test_chain_part_stops_at_a_gap() -> None:
    validated: list[int] = []

    def validator(match: Match) -> bool:
        validated.append(match.start)
        return True

    rebulk = Rebulk()
    rebulk.chain().string("a").regex(r"\d", validator=validator).repeater("*")

    assert [m.raw for m in rebulk.matches("a12 3 4 5")] == ["a12"]
    assert validated == [1, 2, 4]


def test_chain_validator_sees_the_preceding_character() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", validator=partial(chars_before, " "))

    assert [m.span for m in rebulk.matches("12")] == [(0, 1)]
    assert [m.span for m in rebulk.matches("12 3")] == [(0, 1), (3, 4)]


def test_chain_part_validator_sees_the_preceding_character() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"[a-z ]").regex(r"\d", validator=partial(chars_before, " ")).repeater(1)

    assert [m.raw for m in rebulk.matches(" 1")] == [" 1"]
    assert "1" not in "".join(str(m.raw) for m in rebulk.matches("a1"))


@pytest.mark.parametrize("pattern", [r"^\d", r"\b\d", r"(?<!\d)\d"])
def test_chain_regex_sees_the_text_before_its_start(pattern: str) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(pattern).regex(r"\d").regex("x")

    assert [m.span for m in rebulk.matches("23x")] == [(0, 3)]
    assert not rebulk.matches("123x")


def test_chain_part_regex_sees_the_text_before_the_part() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex("[a-]").regex(r"\b\d").regex(r"(?<=\d)x")

    assert [m.span for m in rebulk.matches("a1x -1x")] == [(4, 7)]


class _OverridingPattern(RePattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            match.tags.append("overridden")
            match.raw_start, match.raw_end = match.span
            yield match


class _InheritingPattern(_OverridingPattern):
    pass


class _OverridingMixin:
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):  # type: ignore[misc]
            match.tags.append("overridden")
            match.raw_start, match.raw_end = match.span
            yield match


class _MixedPattern(_OverridingMixin, RePattern):
    pass


@pytest.mark.parametrize("pattern_class", [_OverridingPattern, _InheritingPattern, _MixedPattern])
def test_chain_part_uses_an_overridden_match(pattern_class: type[RePattern]) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("ab").regex(r"\d")
    part.pattern = pattern_class(r"(?P<digit>\d)", name="part", every=True)

    (match,) = rebulk.matches("ab1")
    (whole,) = match.children.named("part")
    (digit,) = match.children.named("digit")
    assert (whole.span, whole.tags, digit.span) == ((2, 3), ["overridden"], (2, 3))
    assert (whole.raw_start, whole.raw_end) == (2, 3)


class _GroupingPattern(RePattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for inner in ("1", "2"):
            yield from RePattern(inner, post_match_processor=self._kwargs["inner"]).matches(input_string, context)


@pytest.mark.parametrize("inner", [None, copy.copy, partial(_moved_match, start=0, end=0)])
@pytest.mark.parametrize("processor", _PROCESSORS)
def test_chain_part_counts_the_matches_given_by_other_patterns(
    processor: str, inner: Callable[[Match], Match] | None
) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().regex("")
    part.pattern = _GroupingPattern("", inner=inner, **_replacing_processor(processor))

    assert [m.raw for m in rebulk.matches("12")] == ["1", "2"]


class _OverridingString(StringPattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            match.tags.append("overridden")
            yield match


class _OverridingChain(Chain):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            match.tags.append("overridden")
            yield match


def test_chain_string_part_uses_an_overridden_match() -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("ab").string("1")
    part.pattern = _OverridingString("1", name="part")

    (match,) = rebulk.matches("ab1")
    assert [(m.span, m.tags) for m in match.children.named("part")] == [((2, 3), ["overridden"])]


def test_nested_chain_with_an_overridden_match_goes_on_from_the_end_of_its_shortened_match() -> None:
    rebulk = Rebulk()
    outer: Any = rebulk.chain().string("xyz")
    outer = outer._builder
    nested = outer.chain(validator=lambda match: len(match.children) == 1)
    nested._chain.__class__ = _OverridingChain
    nested.regex(r"\d-", validator=_trim_dash).repeater("+")
    outer.regex(r"\d-", validator=_trim_dash)

    (match,) = rebulk.matches("xyz1-2-")
    assert (match.span, [child.span for child in match.children]) == (
        (0, 6),
        [(0, 3), (3, 4), (3, 4), (5, 6)],
    )


class _CopyingChain(Chain):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        return map(copy.copy, super()._match(pattern, input_string, context))


def test_chain_shortened_copy_is_the_parent_of_its_children() -> None:
    chain = _CopyingChain(validator=lambda match: len(match) == 1)
    chain.parts = Rebulk().chain().regex(r"\d").repeater("+")._chain.parts

    match = chain.matches("12")[0]
    assert match.span == (0, 1)
    assert match.children[0].parent is match


class _DelegatingChain(Chain):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for part in self.parts:
            yield from part.pattern.matches(input_string, context)


def test_chain_shortens_again_a_match_already_shortened() -> None:
    nested: Any = Rebulk().chain()
    nested.chain(validator=lambda match: len(match) <= 2).regex(r"\d").repeater("+")
    chain = _DelegatingChain(validator=lambda match: len(match) != 2)
    chain.parts = nested._chain.parts

    assert [match.span for match in chain.matches("12345")] == [(0, 1), (2, 3), (4, 5)]


def test_nested_chain_uses_an_overridden_match() -> None:
    nested = _OverridingChain(name="part")
    nested.parts = Rebulk().chain().regex(r"\d", name="digit").regex("x")._chain.parts
    rebulk = Rebulk()
    part = rebulk.chain().string("ab").string("1")
    part.pattern = nested

    (match,) = rebulk.matches("ab1x")
    assert [(m.span, m.tags) for m in match.children.named("part")] == [((2, 4), ["overridden"])]
    assert [m.span for m in match.children.named("digit")] == [(2, 3)]


def test_chain_part_matches() -> None:
    part = Rebulk().chain().regex(r"\d", validator=lambda match: match.value != "2").repeater("+")

    matches, raw_matches = part.matches("a12 3", with_raw_matches=True)
    assert [m.span for m in matches] == [(1, 2)]
    assert [m.span for m in raw_matches] == [(1, 2), (2, 3)]
    assert [m.span for m in part.matches("a12 3")] == [(1, 2)]
    assert part.pattern.matches("a12", with_raw_matches=True)[0] == matches


class _FlatPattern(RePattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            yield match
            yield from match.children


def test_chain_part_match_yielded_with_its_parent_and_alone() -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("ab").regex(r"\d").repeater("+")
    part.pattern = _FlatPattern(r"(?P<digit>\d)")

    (match,) = rebulk.matches("ab1")
    assert match.span == (0, 3)
    assert {digit.span for digit in match.children.named("digit")} == {(2, 3)}


class _ChildrenPattern(RePattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            yield from match.children


def test_chain_part_yielding_only_children_stops_at_a_gap() -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("ab").regex(r"\d")
    part.pattern = _ChildrenPattern(r"(?P<digit>\d)")

    assert not rebulk.matches("ab-1")
    assert [m.span for m in rebulk.matches("ab1")] == [(0, 3)]


class _IndexedPattern(RePattern):
    def _match(self, pattern: Any, input_string: str, context: dict[str, Any] | None = None) -> Iterator[Match]:
        for match in super()._match(pattern, input_string, context):
            assert match.children.next(match.children[0])
            assert match.children.at_index(match.start)
            assert match.children.ending(match.end)
            yield match


def _split_digits(match: Match) -> None:
    for index, name in enumerate("xy", match.start):
        match.children.append(Match(index, index + 1, name=name, parent=match, input_string=match.input_string))


def _functional_digits(string: str) -> tuple[int, int] | None:
    index = string.find("12")
    return (index, index + 2) if index > -1 else None


@pytest.mark.parametrize(
    "pattern",
    [
        RePattern(r"(?P<x>\d)(?P<y>\d)"),
        _OverridingPattern(r"(?P<x>\d)(?P<y>\d)", every=True),
        _IndexedPattern(r"(?P<x>\d)(?P<y>\d)"),
        StringPattern("12", pre_match_processor=_split_digits),
        FunctionalPattern(_functional_digits, pre_match_processor=_split_digits),
        Rebulk().chain().string("1", name="x").string("2", name="y")._chain,
    ],
    ids=["regex", "custom", "custom indexed", "string", "functional", "chain"],
)
@pytest.mark.parametrize("nested", [False, True])
def test_chain_part_children_are_found_by_position(pattern: Pattern, nested: bool) -> None:
    rebulk = Rebulk()
    chain = rebulk.chain().string("abc")
    part = (chain.chain() if nested else chain).string("def").string("12")
    part.pattern = pattern

    (match,) = rebulk.matches("abcdef12")
    x, y = match.children.named("x")[0], match.children.named("y")[0]
    assert x.parent
    children = x.parent.children
    assert (x.span, y.span) == ((6, 7), (7, 8))
    assert children.next(x) == [y]
    assert children.previous(y) == [x]
    assert children.starting(6) == children.at_index(6) == children.ending(7) == [x]
    assert children.starting(7) == children.at_index(7) == children.ending(8) == [y]
    assert not children.starting(0)
    assert not children.holes(6)
    assert [(hole.span, hole.value) for hole in children.holes()] == [((0, 6), "abcdef")]


@pytest.mark.parametrize(
    "pattern",
    [RePattern(r"(?P<x>\d)(?P<y>\d)", children=True), _ChildrenPattern(r"(?P<x>\d)(?P<y>\d)")],
    ids=["regex", "custom"],
)
def test_chain_children_are_found_by_position(pattern: Pattern) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("abcdef").regex(r"\d").repeater("+")
    part.pattern = pattern

    (match,) = rebulk.matches("abcdef12")
    word, x, y = match.children
    assert (x.span, y.span) == ((6, 7), (7, 8))
    assert match.children.next(word) == match.children.at_index(6) == [x]
    assert match.children.next(x) == match.children.at_index(7) == [y]
    assert not match.children.holes()


def test_chain_children_are_found_by_position_once_shortened_by_its_validator() -> None:
    def validator(match: Match) -> bool:
        children = match.children
        assert children.at_index(match.end - 1) == children.ending(match.end) == [children[-1]]
        return len(match) <= 4

    rebulk = Rebulk()
    rebulk.chain(validator=validator).string("ab").regex(r"\d", name="digit").repeater("+")

    (match,) = rebulk.matches("xab123")
    word, first, second = match.children
    assert match.span == (1, 5)
    assert match.children.next(word) == [first]
    assert match.children.next(first) == [second]
    assert not match.children.next(second)
    assert not match.children.at_index(5)
    assert [hole.span for hole in match.children.holes()] == [(0, 1), (5, 6)]


def test_chain_string_part_with_a_start_option() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").string("b", start=3)

    assert [m.span for m in rebulk.matches("ab ab")] == [(3, 5)]


def _functional_digit(string: str) -> tuple[int, int] | None:
    index = string.find("1")
    return (index, index + 1) if index > -1 else None


@pytest.mark.parametrize(
    "add_part",
    [
        lambda chain, options: chain.regex(r"(?P<child>\d)", **options),
        lambda chain, options: chain.string("1", **options),
        lambda chain, options: chain.functional(_functional_digit, **options),
        lambda chain, options: chain.chain(**options).regex(r"\d"),
    ],
    ids=["regex", "string", "functional", "chain"],
)
@pytest.mark.parametrize(
    "option", ["validator", "pre_match_processor", "post_match_processor", "post_processor", "formatter"]
)
def test_chain_part_callables_get_positions_in_the_whole_string(
    add_part: Callable[[Any, dict[str, Any]], Any], option: str
) -> None:
    seen: list[tuple[Any, ...]] = []

    def read(match: Match) -> None:
        for each in [match, *match.children]:
            seen.append((each.span, each.input_string, each.raw))

    def validator(match: Match) -> bool:
        read(match)
        return True

    def processor(match: Match) -> Match:
        read(match)
        return match

    def post_processor(matches: list[Match], pattern: Any) -> list[Match]:
        for match in matches:
            read(match)
        return matches

    def formatter(value: str) -> str:
        seen.append(((3, 4), "xab1", value))
        return value

    callables: dict[str, Any] = {
        "validator": validator,
        "pre_match_processor": processor,
        "post_match_processor": processor,
        "post_processor": post_processor,
        "formatter": formatter,
    }
    rebulk = Rebulk()
    chain = rebulk.chain()
    chain.string("ab")
    add_part(chain, {option: callables[option]})

    (match,) = rebulk.matches("xab1")
    assert (match.span, match.value) == ((1, 4), "ab1")
    assert match.children[-1].value == "1"
    assert set(seen) == {((3, 4), "xab1", "1")}


def test_chain_part_validator_sets_raw_end() -> None:
    def trim(match: Match) -> bool:
        if str(match.raw).endswith("-"):
            match.raw_end = match.end
            match.end -= 1
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d-?", validator=trim)

    assert [(m.value, m.span) for m in rebulk.matches("1-")] == [("1", (0, 1))]
    assert [(m.value, m.span) for m in rebulk.matches("1-2-")] == [("1", (0, 1)), ("2", (2, 3))]


def _consume_dash(match: Match) -> bool:
    if str(match.raw).endswith("-"):
        match.raw_end = match.end
        match.end -= 1
    return True


def test_nested_chain_goes_on_from_the_raw_end_of_its_last_part() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"\d-?", validator=_consume_dash)
    outer.string("x")

    (match,) = rebulk.matches("1-x")
    assert (match.value, match.span) == ("1-x", (0, 3))
    nested = match.children[1]
    assert (nested.value, nested.raw, nested.span) == ("1", "1", (0, 1))
    assert (nested.raw_start, nested.raw_end) == (0, 1)


def test_nested_chain_goes_on_from_the_end_of_a_group_shorter_than_its_pattern() -> None:
    def results(end: str) -> list[tuple[int, int]]:
        rebulk = Rebulk()
        outer = rebulk.chain()
        outer.chain().regex(r"(\d)-", children=True)
        outer.string(end)
        return [match.span for match in rebulk.matches("1-x")]

    assert results("x") == []
    assert results("-x") == [(0, 3)]


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor", "post_processor"])
@pytest.mark.parametrize(("raw_end", "expected"), [(None, []), (2, [(0, 3)])])
def test_nested_chain_goes_on_from_the_raw_end_set_by_the_processor_of_its_last_part(
    processor: str, raw_end: int | None, expected: list[tuple[int, int]]
) -> None:
    def shorten(match: Match) -> Match:
        shorter = Match(match.start, match.end - 1, input_string=match.input_string)
        shorter.raw_end = raw_end
        return shorter

    def shorten_all(matches: list[Match], pattern: Any) -> list[Match]:
        return [shorten(match) for match in matches]

    rebulk = Rebulk()
    outer = rebulk.chain()
    options: dict[str, Any] = {processor: shorten_all if processor == "post_processor" else shorten}
    outer.chain().regex(r"\d-", **options)
    outer.string("x")

    assert [match.span for match in rebulk.matches("1-x")] == expected


def test_nested_chain_repeats_from_the_raw_end_of_its_last_part() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"\d-?", validator=_consume_dash)
    outer._chain.parts[0].repeater("+")

    assert [(m.value, m.span) for m in rebulk.matches("1-2-3 4")] == [("1-2-3", (0, 5)), ("4", (6, 7))]


def test_nested_chain_is_retried_from_the_raw_end_of_its_last_part() -> None:
    searched: list[int] = []

    def search(string: str) -> tuple[int, int] | None:
        searched.append(len(string))
        return (0, 2) if string.startswith("1-") else None

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().functional(search, validator=_consume_dash)
    outer.string("x")

    assert not rebulk.matches("1-1-")
    assert 3 not in searched


def test_deeply_nested_chain_goes_on_from_the_raw_end_of_its_last_part() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().chain().regex(r"\d-?", validator=_consume_dash)
    outer.string("x")

    assert [(m.value, m.span) for m in rebulk.matches("1-x")] == [("1-x", (0, 3))]


@pytest.mark.parametrize(
    ("pattern", "options"),
    [
        (r"(?P<digit>\d)-?", {"validator": {"__parent__": _consume_dash}, "validate_all": True, "children": True}),
        (r"(?P<digit>\d)-?", {"validator": {"__parent__": _consume_dash}, "every": True}),
        (r"(?P<digit>\d-?)", {"validator": {"digit": _consume_dash}, "children": True}),
    ],
)
def test_nested_chain_goes_on_from_the_raw_end_of_a_part_with_children(pattern: str, options: dict[str, Any]) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(pattern, **options)
    outer.string("x")

    assert [m.span for m in rebulk.matches("1-x")] == [(0, 3)]


@pytest.mark.parametrize(("input_string", "expected"), [("1-2-x", []), ("1-22x", [(0, 5)])])
def test_nested_chain_shortened_goes_on_from_the_parts_left(input_string: str, expected: list[tuple[int, int]]) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(validator=lambda match: len(match.children) == 1).regex(r"\d-?", validator=_consume_dash).repeater("+")
    outer.regex(r"2+x")

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_nested_chain_refused_goes_on_from_the_raw_end_of_its_last_part() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(validator=lambda match: False).regex(r"\d-?", validator=_consume_dash).repeater("+")
    outer.string("x")

    assert [m.span for m in rebulk.matches("1-2-x")] == [(4, 5)]


def test_nested_chain_with_a_raw_end_before_its_end_goes_on_from_its_end() -> None:
    def drop_dash(match: Match) -> bool:
        match.raw_end = match.end - 1
        return True

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"\d-", validator=drop_dash)
    outer.string("x")

    assert [m.span for m in rebulk.matches("1-x")] == [(0, 3)]


def test_nested_chain_cut_by_its_validator_goes_on_from_its_new_end() -> None:
    def keep_first(match: Match) -> bool:
        match.end = match.start + 1
        return True

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(validator=keep_first).regex(r"\d+-?", validator=_consume_dash)
    outer.regex(r"\d-x")

    assert [m.span for m in rebulk.matches("12-x")] == [(0, 4)]


@pytest.mark.parametrize("cut_twice", [False, True])
def test_deeply_nested_chain_cut_by_its_validator_goes_on_from_its_new_end(cut_twice: bool) -> None:
    def keep_first(match: Match) -> bool:
        match.end = match.start + 1
        return True

    rebulk = Rebulk()
    outer = rebulk.chain()
    middle = outer.chain(**({"validator": keep_first} if cut_twice else {}))
    middle.chain(validator=keep_first).regex(r"\d+-?", validator=_consume_dash)
    outer.regex(r"\d-x")

    assert [m.span for m in rebulk.matches("12-x")] == [(0, 4)]


def test_deeply_nested_chain_goes_on_from_the_raw_end_its_validator_sets() -> None:
    def keep_first(match: Match) -> bool:
        match.raw_end = match.start + 2
        match.end = match.start + 1
        return True

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().chain(validator=keep_first).regex(r"\d+-?", validator=_consume_dash)
    outer.string("3-x")

    assert [m.span for m in rebulk.matches("123-x")] == [(0, 5)]


@pytest.mark.parametrize(
    ("pattern", "names", "input_string"),
    [
        (r"(?P<a>\d-?)(?P<b>\d)-?", ["a"], "1-2-x"),
        (r"(?P<a>\d-?)(?P<b>\d)-?", ["a"], "12-x"),
        (r"(?P<a>\d-?)(?P<b>\d-?)-?", ["b"], "12--x"),
        (r"(?P<a>\d-?)(?P<b>\d-?)-?", ["a", "b"], "1-2--x"),
        (r"(?P<b>(?P<a>\d-)\d)-?", ["a"], "1-2-x"),
    ],
)
def test_nested_chain_goes_on_from_the_raw_end_of_the_last_child(
    pattern: str, names: list[str], input_string: str
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(pattern, validator=dict.fromkeys(names, _consume_dash), children=True)
    outer.string("-x")

    assert [m.span for m in rebulk.matches(input_string)] == [(0, len(input_string))]


def _copy(match: Match) -> Match:
    return Match(match.start, match.end, input_string=match.input_string)


def _copy_all(matches: list[Match], pattern: Any) -> list[Match]:
    return [_copy(match) for match in matches]


_COPYING_PROCESSORS = [{"post_match_processor": _copy}, {"post_processor": _copy_all}]


@pytest.mark.parametrize("options", _COPYING_PROCESSORS)
@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        ("1-2-3", [[(0, 1), (2, 3), (4, 5)]]),
        ("123", [[(0, 1), (1, 2), (2, 3)]]),
        ("1-2 3", [[(0, 1), (2, 3)], [(4, 5)]]),
        ("1--2", [[(0, 1)], [(3, 4)]]),
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_chain_part_repeats_when_its_processor_returns_new_matches(
    nested: bool, input_string: str, expected: list[list[tuple[int, int]]], options: dict[str, Any]
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    if nested:
        outer.chain(**options).regex(r"\d-?", validator=_consume_dash)
    else:
        outer.regex(r"\d-?", validator=_consume_dash, **options)
    outer._chain.parts[0].repeater("+")

    assert [[m.span for m in match.children] for match in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize("options", [{}, *_COPYING_PROCESSORS])
@pytest.mark.parametrize(
    ("patterns", "refused", "input_string", "expected"),
    [
        ([r"\d|-"], "-+", "1-2", [[(0, 1)]]),
        ([r"\d|-"], "-+", "1--2", [[(0, 1)]]),
        ([r"\d|-"], "-+", "12", [[(0, 1), (1, 2)]]),
        ([r"\d-?|-"], "-+", "1-2", [[(0, 1), (2, 3)]]),
        ([r"\d-?|-"], "-+", "1--2", [[(0, 1)]]),
        ([r"\d-?", r"(?<=\d)-+"], "-+", "1--2", [[(0, 1)], [(3, 4)]]),
        ([r"\d", r"\d-"], r"\d-", "1-2", [[(0, 1), (2, 3)]]),
        ([r"\d", r"\d-"], r"\d-", "1-2-3", [[(0, 1), (2, 3), (4, 5)]]),
    ],
)
def test_chain_part_stops_at_the_text_of_a_refused_repetition(
    patterns: list[str], refused: str, input_string: str, expected: list[list[tuple[int, int]]], options: dict[str, Any]
) -> None:
    def refuse(match: Match) -> bool:
        is_refused = re.fullmatch(refused, str(match.raw)) is not None
        return _consume_dash(match) and not is_refused

    rebulk = Rebulk()
    rebulk.chain().regex(*patterns, validator=refuse, **options).repeater("+")

    assert [[m.span for m in match.children] for match in rebulk.matches(input_string)] == expected


def _copy_first(matches: list[Match], pattern: Any) -> list[Match]:
    matches.insert(0, _copy(matches.pop(0)))
    return matches


@pytest.mark.parametrize("post_processor", [_copy_all, _copy_first])
@pytest.mark.parametrize(
    ("pattern", "options", "expected"),
    [
        (r"(\d-?)", {"validator": _consume_dash, "children": True}, [[(0, 1), (2, 3), (4, 5)]]),
        (r"(\d)-?", {"children": True}, [[(0, 1), (2, 3), (4, 5)]]),
    ],
)
def test_chain_part_repeats_when_its_processor_returns_new_children(
    pattern: str,
    options: dict[str, Any],
    expected: list[list[tuple[int, int]]],
    post_processor: Callable[[list[Match], Any], list[Match]],
) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(pattern, post_processor=post_processor, **options).repeater("+")

    assert [[m.span for m in match.children] for match in rebulk.matches("1-2-3")] == expected


@pytest.mark.parametrize("options", _COPYING_PROCESSORS)
@pytest.mark.parametrize(("patterns", "expected"), [((r"\d", r"\d-"), [(0, 3)]), ((r"\d-", r"\d"), [(0, 1), (2, 3)])])
def test_chain_part_new_match_goes_on_after_the_text_its_pattern_consumed(
    patterns: tuple[str, str], expected: list[tuple[int, int]], options: dict[str, Any]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(*patterns, validator=_consume_dash, **options).repeater("+")

    assert [m.span for m in rebulk.matches("1-2-")] == expected


@pytest.mark.parametrize("options", _COPYING_PROCESSORS)
@pytest.mark.parametrize("input_string", ["1-2-3-x", "1-2-3x", "123x", "123-x"])
def test_nested_chain_goes_on_after_the_new_matches_of_the_processor_of_its_last_part(
    input_string: str, options: dict[str, Any]
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"\d-?", validator=_consume_dash, **options).repeater("+")
    outer.string("x")

    assert [m.span for m in rebulk.matches(input_string)] == [(0, len(input_string))]


def _keep_raw_span(match: Match) -> bool:
    match.raw_start, match.raw_end = match.span
    return True


def _keep_raw_span_and_cut(match: Match) -> bool:
    match.raw_end = match.end
    match.end -= 1
    return True


@pytest.mark.parametrize("validator", [_keep_raw_span, _keep_raw_span_and_cut])
def test_nested_chain_goes_on_from_the_raw_end_of_its_last_part_when_its_validator_keeps_its_raw_end(
    validator: Callable[[Match], bool],
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(validator=validator).regex(r"\d+-?", validator=_consume_dash)
    outer.string("x")

    assert [m.span for m in rebulk.matches("12-x")] == [(0, 4)]


def test_nested_chain_goes_on_from_the_raw_end_its_validator_sets() -> None:
    def consume_first(match: Match) -> bool:
        match.raw_end = match.start + 1
        return True

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(validator=consume_first).regex(r"\d+-?", validator=_consume_dash)
    outer.string("2-x")

    assert [m.span for m in rebulk.matches("12-x")] == [(0, 4)]


@pytest.mark.parametrize(
    ("input_string", "expected"), [("a1-x", [(0, 4)]), ("a1x", []), ("a1-1-x", [(0, 6)]), ("a1-", [(0, 1)])]
)
def test_nested_chain_goes_on_from_the_raw_end_of_its_hidden_last_part(
    input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().string("a").regex(r"\d-?", validator=_consume_dash).repeater("+").hidden()
    outer.string("x").repeater("?" if input_string == "a1-" else 1)

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_nested_chain_goes_on_from_the_raw_end_of_its_refused_last_part() -> None:
    def refuse(match: Match) -> bool:
        return not _consume_dash(match)

    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().string("a").regex(r"\d-?", validator=refuse)
    outer.string("x")

    assert [m.span for m in rebulk.matches("a1-x")] == [(0, 4)]


def test_chain_is_retried_from_its_first_match_before_a_hidden_part() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"[a\d]").regex(r"\d-?", validator=_consume_dash).hidden().string("2x")

    assert [m.span for m in rebulk.matches("a11-2x")] == [(1, 6)]


def test_chain_is_retried_from_its_first_match_before_a_refused_repetition() -> None:
    def refuse(match: Match) -> bool:
        return not str(match.raw).endswith("-") or not _consume_dash(match)

    rebulk = Rebulk()
    rebulk.chain().regex(r"a-?", validator=refuse).repeater("{2}").string("x")

    assert [m.span for m in rebulk.matches("aa-ax")] == [(3, 5)]


def test_chain_is_retried_after_its_hidden_first_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d").hidden().regex(r"\d").string("x")

    assert [m.span for m in rebulk.matches("123x")] == [(2, 4)]


def test_chain_is_retried_after_its_first_match_refused_by_the_chain_breaker() -> None:
    rebulk = Rebulk()
    rebulk.chain(chain_breaker=lambda matches: matches[-1].raw == "1").regex(r"\d").regex(r"\d").string("x")

    assert [m.span for m in rebulk.matches("123x")] == [(1, 4)]


def test_chain_is_retried_after_its_first_match_refused_by_a_validator() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", validator=lambda match: match.raw != "1").regex(r"\d").string("x")

    assert [m.span for m in rebulk.matches("123x")] == [(1, 4)]


def test_chain_is_retried_after_the_first_repetition_of_its_hidden_first_part() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d").repeater("{2}").hidden().regex(r"\d").string("x")

    assert [m.span for m in rebulk.matches("1234x")] == [(3, 5)]


def test_chain_is_retried_after_the_text_consumed_by_its_hidden_first_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"1-?|-2", validator=_consume_dash).hidden().regex(r"\d").string("x")

    assert [m.span for m in rebulk.matches("1-23x")] == []


@pytest.mark.parametrize("patterns", [("1", "2"), ("2", "1")])
@pytest.mark.parametrize(
    ("options", "hidden", "expected"),
    [
        ({}, True, [(3, 4)]),
        ({"validator": lambda match: match.raw != "2"}, False, [(2, 4)]),
        ({"validator": lambda match: False}, False, [(3, 4)]),
    ],
)
def test_chain_is_retried_after_the_earliest_match_of_its_first_part(
    patterns: tuple[str, str], options: dict[str, Any], hidden: bool, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(*patterns, **options).hidden(hidden).string("x")

    assert [m.span for m in rebulk.matches("1 1x 2")] == expected


def test_chain_is_retried_after_the_shortest_of_the_earliest_matches_of_its_first_part() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d+", r"\d").hidden().string("3x")

    assert [m.span for m in rebulk.matches("123x")] == [(2, 4)]


@pytest.mark.parametrize("children", [False, True])
def test_chain_is_retried_after_its_whole_first_match_with_or_without_children(children: bool) -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"(?P<a>\d)(?P<b>\d)", children=children).string("x")

    assert [m.span for m in rebulk.matches("123x")] == []
    assert [m.span for m in rebulk.matches("1234x")] == [(2, 5)]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("repeater", "input_string", "expected"),
    [
        ("{2}", "1 23", [(2, 4)]),
        ("{2}", "123 45", [(0, 2), (4, 6)]),
        ("{2,}", "1 234 5", [(2, 5)]),
        ("{2,3}", "1 2345 67", [(2, 5), (7, 9)]),
        ("{3}", "1 23 45 678", [(8, 11)]),
        ("{2}", "1 2 3", []),
    ],
)
def test_chain_is_retried_after_its_first_part_is_repeated_too_few_times(
    nested: bool, repeater: str, input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if nested:
        chain = chain.chain()
    chain.regex(r"\d").repeater(repeater)

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_chain_is_retried_after_its_hidden_first_part_is_repeated_too_few_times() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d").repeater(2).hidden().regex("a", "1")

    assert [m.span for m in rebulk.matches("12x211")] == [(5, 6)]


@pytest.mark.parametrize("optional", [False, True])
def test_chain_is_retried_after_or_inside_the_first_match_repeated_too_few_times(optional: bool) -> None:
    rebulk = Rebulk()
    chain = rebulk.chain()
    if optional:
        chain.string("a").repeater("?")
    chain.regex(r"\d{3}|\d").repeater(2)

    assert [m.span for m in rebulk.matches("123 45")] == ([(1, 3), (4, 6)] if optional else [(4, 6)])


def test_chain_stops_when_its_repeated_first_part_is_not_found_any_more() -> None:
    searched: list[int] = []

    class CountingPattern(RePattern):
        def _match_from(
            self, pattern: Any, input_string: str, start: int, context: dict[str, Any] | None
        ) -> Iterator[Match]:
            searched.append(start)
            return super()._match_from(pattern, input_string, start, context)

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d").repeater(2).pattern = CountingPattern(r"\d")

    assert not rebulk.matches("1 2" + " " * 50)
    assert searched == [0, 1, 3]


@pytest.mark.parametrize("raw_end", [0, 2])
def test_chain_is_retried_further_than_a_repeated_first_match_moved_back(raw_end: int) -> None:
    def move_back(match: Match) -> bool:
        match.raw_end = raw_end
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", validator=move_back).repeater(3)

    assert not rebulk.matches("  1 2 3")


def _count_repeated_first_part_calls(length: int, text: str, nested: str | None) -> tuple[int, int]:
    validated = 0

    def validator(match: Match) -> bool:
        nonlocal validated
        validated += 1
        return True

    rebulk = Rebulk().defaults(validator=validator)
    outer: Any = rebulk.chain()
    chain = outer
    if nested:
        outer.string("x")
        chain = outer.chain().defaults(validator=validator)
    chain.regex(r"\d").repeater(3)
    if nested:
        outer._chain.parts[1].repeater(nested)

    return len(rebulk.matches(text * length)), validated


@pytest.mark.parametrize(
    ("text", "nested", "kept"),
    [
        ("1 ", None, 0),
        ("12 ", None, 0),
        ("12 345 ", None, 1),
        ("x1 ", "{1}", 0),
        ("x12 x345 ", "{1}", 1),
        ("x12 x345678 ", "+", 1),
        ("x12 x345678 ", "?", 2),
    ],
)
def test_chain_calls_grow_with_its_string_when_its_first_part_is_repeated(
    text: str, nested: str | None, kept: int
) -> None:
    counts = [_count_repeated_first_part_calls(length, text, nested) for length in (50, 100, 150)]
    assert [matches for matches, _ in counts] == [50 * kept, 100 * kept, 150 * kept]

    first, second, third = (validated for _, validated in counts)
    assert third - second == second - first > 0


def _count_first_part_calls(
    length: int, text: str, patterns: list[str], processors: list[str], nested: bool, repeater: str
) -> tuple[int, int, int]:
    validated = processed = 0

    def validator(match: Match) -> bool:
        nonlocal validated
        validated += 1
        return True

    def processor(match: Match) -> Match:
        nonlocal processed
        processed += 1
        return copy.copy(match)

    options = dict.fromkeys(processors, processor)
    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if nested:
        chain.chain(validator=validator, **options).regex(*patterns, validator=validator)
    else:
        chain.regex(*patterns, validator=validator, **options)
    chain._chain.parts[0].repeater(repeater)
    chain.string("x")

    return len(rebulk.matches(text * length)), validated, processed


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("patterns", "processors"),
    [
        ([r"\d", "a"], []),
        ([r"\d"], ["pre_match_processor"]),
        ([r"\d"], ["post_match_processor"]),
        ([r"\d", "a"], ["pre_match_processor", "post_match_processor"]),
    ],
)
@pytest.mark.parametrize(
    ("text", "repeater", "kept"),
    [("1 ", "1", 0), ("1 ", "3", 0), ("1 ", "+", 0), ("12 1x ", "+", 1), ("1 ", "?", 0), ("1 x ", "*", 1)],
)
def test_chain_calls_grow_with_its_string_when_its_first_part_has_several_patterns_or_a_processor(
    patterns: list[str], processors: list[str], nested: bool, text: str, repeater: str, kept: int
) -> None:
    counts = [_count_first_part_calls(length, text, patterns, processors, nested, repeater) for length in (20, 40, 60)]
    assert [matches for matches, _, _ in counts] == [20 * kept, 40 * kept, 60 * kept]

    for first, second, third in list(zip(*counts, strict=True))[1 : 3 if processors else 2]:
        assert third - second == second - first > 0


class _CountingRegex:
    def __init__(self, pattern: str) -> None:
        self._regex = remodule.re.compile(pattern)
        self.searched: list[int] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._regex, name)

    def finditer(self, string: str, pos: int) -> Iterator[Any]:
        self.searched.append(pos)
        return iter(self._regex.finditer(string, pos))


@pytest.mark.parametrize("nested", [False, True])
def test_chain_searches_an_absent_pattern_of_its_first_part_once(nested: bool) -> None:
    absent = _CountingRegex("a")
    rebulk = Rebulk()
    outer: Any = rebulk.chain()
    chain = outer.chain() if nested else outer
    chain.regex(r"\d", "b")._chain.parts[0].pattern._patterns[1] = absent
    outer.string("x")

    assert not rebulk.matches("1 " * 50)
    assert absent.searched == [0]


class _AtStartPattern(RePattern):
    def _match_from(
        self, pattern: Any, input_string: str, start: int, context: dict[str, Any] | None
    ) -> Iterator[Match]:
        return (match for match in super()._match_from(pattern, input_string, start, context) if match.start == start)


@pytest.mark.parametrize("repeater", ["1", "+"])
def test_chain_searches_again_the_patterns_of_a_class_that_depends_on_where_the_search_starts(repeater: str) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().string("-").regex("a", "b").repeater(repeater)
    part.pattern = _AtStartPattern("a", "b")

    assert [m.span for m in rebulk.matches("-1 -a")] == [(3, 5)]


@pytest.mark.skipif(not remodule.REGEX_ENABLED, reason="re has no pattern that depends on where the search starts")
@pytest.mark.parametrize(
    ("patterns", "input_string", "expected"),
    [
        ((r"\Ga", r"\Gb"), "-1 -a!", [(3, 6)]),
        ((r"x\Ka", "q"), "-xa!", []),
        ((r"-\Ka", "a"), "-a!", [(0, 3)]),
        ((r"1(*SKIP)2|a", "b"), "-1a -a!", [(4, 7)]),
        ((r"\\G", "a"), "-a!", [(0, 3)]),
        (("a", "b"), "-1 -a!", [(3, 6)]),
    ],
)
def test_chain_searches_again_the_patterns_that_depend_on_where_the_search_starts(
    patterns: tuple[str, str], input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("-").regex(*patterns).string("!")

    assert [m.span for m in rebulk.matches(input_string)] == expected


@pytest.mark.skipif(not remodule.REGEX_ENABLED, reason="re has no pattern that sets the start of its match")
def test_chain_first_part_sets_the_start_of_its_match_after_the_start_of_the_search() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"x\Ka", "q").repeater("+").string("!")

    assert [m.span for m in rebulk.matches("xa!")] == [(1, 3)]


def test_chain_lowers_the_case_of_its_string_once() -> None:
    lowered = 0

    class CountingString(str):
        __slots__ = ()

        def lower(self) -> str:
            nonlocal lowered
            lowered += 1
            return super().lower()

    rebulk = Rebulk()
    rebulk.chain().string("1", "a", ignore_case=True).string("x")

    assert not rebulk.matches(CountingString("1 " * 50))
    assert lowered == 1


def test_chain_post_processor_is_given_every_match() -> None:
    given: list[int] = []

    def post_processor(matches: list[Match], pattern: Any) -> list[Match]:
        given.append(len(matches))
        return matches

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", "a", post_processor=post_processor).string("x")

    assert not rebulk.matches("1 a 1 ")
    assert given == [3, 2, 1, 0]


def test_nested_chain_post_processor_is_given_every_match() -> None:
    given: list[list[tuple[int, int]]] = []

    def post_processor(matches: list[Match], pattern: Any) -> list[Match]:
        given.append([match.span for match in matches])
        return matches

    rebulk = Rebulk()
    chain = rebulk.chain()
    chain.string("a")
    chain.chain(post_processor=post_processor).regex(r"\d").string("y")

    assert [m.span for m in rebulk.matches("a1y1 1y")] == [(0, 3)]
    assert given == [[(1, 3), (5, 7)]]


def test_nested_chain_function_is_given_the_text_after_the_previous_part() -> None:
    def function(string: str) -> list[tuple[int, int]]:
        return [(string.index("a"), len(string))] if string.startswith("a") else [(string.index("a"), len(string) - 1)]

    rebulk = Rebulk()
    rebulk.chain().string("-").chain().functional(function).repeater("?")

    assert [m.span for m in rebulk.matches("--aa")] == [(1, 4)]


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor"])
@pytest.mark.parametrize("optional", [False, True])
@pytest.mark.parametrize(
    ("repeater", "input_string", "expected"),
    [
        ("1", "-a1", [(0, 3)]),
        ("1", "-aa1", [(0, 4)]),
        ("+", "-a1aa1", [(0, 6)]),
        ("+", "-a1aaa1", [(0, 3)]),
        ("1", "-aaa1", []),
    ],
)
def test_nested_chain_match_is_moved_back_by_its_processor_after_the_previous_part(
    processor: str, optional: bool, repeater: str, input_string: str, expected: list[tuple[int, int]]
) -> None:
    def move_back(match: Match) -> Match:
        if match.start > 1:
            match.start -= 1
        return match

    rebulk = Rebulk()
    outer: Any = rebulk.chain()
    if optional:
        outer.string("z").repeater("?")
    outer.string("-")
    outer.chain(**{processor: move_back}).string("a").string("1")
    outer._chain.parts[-1].repeater(repeater)

    assert [m.span for m in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize("processor", ["pre_match_processor", "post_match_processor", None])
def test_optional_nested_chain_function_is_given_the_text_after_the_previous_part(processor: str | None) -> None:
    def function(string: str) -> tuple[int, int] | None:
        return (string.index("a"), len(string) - (not string.startswith("a"))) if "a" in string else None

    options: dict[str, Any] = {processor: lambda match: match} if processor else {}
    rebulk = Rebulk()
    outer: Any = rebulk.chain()
    outer.string("z").repeater("?")
    outer.chain(**options).functional(function).repeater("?")

    assert [m.span for m in rebulk.matches("--aa")] == ([(2, 4)] if processor else [(2, 3), (3, 4)])


@pytest.mark.parametrize("repeater", ["?", "*"])
@pytest.mark.parametrize(
    ("input_string", "expected"),
    [
        (" b", [(1, 2)]),
        ("b b", [(0, 1), (2, 3)]),
        ("b ab", [(0, 1), (2, 4)]),
        ("ab b a", [(0, 2), (3, 4)]),
        ("a", []),
    ],
)
def test_chain_is_found_without_its_optional_first_part(
    repeater: str, input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").repeater(repeater).string("b")

    assert [m.span for m in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize(
    ("last_repeater", "expected"),
    [
        ("{1}", [(2, 3), (4, 6), (7, 10), (11, 13)]),
        ("?", [(0, 1), (2, 3), (4, 6), (7, 10), (11, 13), (14, 15)]),
    ],
)
def test_chain_starts_from_the_earliest_of_its_optional_parts(
    last_repeater: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").repeater("?").string("b").repeater("*").string("c").repeater(last_repeater)

    assert [m.span for m in rebulk.matches("b c bc abc ac a")] == expected


def test_chain_with_an_optional_first_part_goes_on_after_a_refused_attempt() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").repeater("?").string("b").string("c")

    assert [m.span for m in rebulk.matches("a b ab bc abc")] == [(7, 9), (10, 13)]


@pytest.mark.parametrize(
    ("optional", "required", "last", "input_string", "expected"),
    [
        ("ab", r"\w\w", "!", "xabcd!", [(1, 6)]),
        ("ab", r"\w\w", "!", "abcd!", [(0, 5)]),
        ("ab", r"\w\w", "!", "xcd!", []),
        (r"\d\d", r"\dx", "", "12x", [(1, 3)]),
        (r"\d\d", r"\dx", "", "123x", [(0, 4)]),
        (r"\d\d", "[a1]", "", "2122a", [(2, 5)]),
    ],
)
def test_chain_is_retried_where_another_of_its_leading_parts_is_found(
    optional: str, required: str, last: str, input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    part = rebulk.chain().regex(optional).repeater("?").regex(required)
    if last:
        part.string(last)

    assert [m.span for m in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize(
    ("repeater", "input_string", "expected"),
    [("{1}", "xabcd", [(1, 5)]), ("+", "cdxabef", [(0, 2)]), ("?", "xab", [(1, 3)])],
)
def test_chain_is_retried_inside_the_text_its_validator_refused(
    repeater: str, input_string: str, expected: list[tuple[int, int]]
) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain().string("ab").repeater("?")
    chain.regex(r"\w\w", validator=lambda match: match.raw != "xa").repeater(repeater)

    assert [m.span for m in rebulk.matches(input_string)] == expected


@pytest.mark.parametrize("hidden", [False, True])
def test_chain_with_an_optional_first_part_goes_on_after_the_text_it_does_not_show(hidden: bool) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain().string("a").repeater("?")
    if hidden:
        chain.regex(r"\d").regex(r"a\d").hidden()
    else:
        chain.regex(r"(?P<number>\d)a\d", children=True)

    assert [m.span for m in rebulk.matches("1a2a3")] == [(0, 1)]


def _empty(match: Match) -> bool:
    match.end = match.start
    return True


@pytest.mark.parametrize("options", [{"children": True}, {"validator": _empty}])
def test_chain_with_an_optional_first_part_goes_on_after_a_last_part_that_keeps_nothing(
    options: dict[str, Any],
) -> None:
    rebulk = Rebulk()
    rebulk.chain().string("a").repeater("?").regex(r"\d").regex(r"a\d", **options)

    assert [m.span for m in rebulk.matches("1a2a3")] == [(0, 1)]


def test_chain_goes_on_inside_the_longest_pattern_of_its_optional_part() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d\d", r"[12]a?").repeater("?").string("1").repeater("*")

    assert (2, 5) in [m.span for m in rebulk.matches("222a1")]


def test_chain_optional_first_part_refuses_its_first_match() -> None:
    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", validator=lambda match: match.raw != "1").repeater("*").string("x")

    assert [m.span for m in rebulk.matches("x 123x 1x")] == [(0, 1), (3, 6), (8, 9)]


def test_chain_optional_first_part_match_is_moved_by_its_validator() -> None:
    def trim(match: Match) -> bool:
        match.start += 1
        return True

    rebulk = Rebulk()
    rebulk.chain().regex(r"-\d", validator=trim).repeater("?").string("x")

    assert [m.span for m in rebulk.matches("x -1x")] == [(0, 1), (3, 5)]


@pytest.mark.parametrize(
    ("patterns", "last", "expected"),
    [
        (("12", "1"), "2x", [(0, 3)]),
        (("12", "1"), "x", []),
        (("1", "12"), "2x", []),
        (("1", "12"), "x", [(0, 3)]),
    ],
)
@pytest.mark.parametrize("optional", [False, True])
def test_chain_part_with_several_patterns_goes_on_after_the_last_declared(
    patterns: tuple[str, str], last: str, expected: list[tuple[int, int]], optional: bool
) -> None:
    rebulk = Rebulk()
    chain: Any = rebulk.chain()
    if optional:
        chain = chain.string("a").repeater("?")
    chain.string(*patterns).string(last)

    assert [m.span for m in rebulk.matches("12x")] == expected


@pytest.mark.parametrize(
    ("refused", "emptied", "expected"), [("2", "", ["1"]), ("", "2", ["1", "3"]), ("1", "", ["2", "3"])]
)
def test_chain_optional_first_part_keeps_its_consecutive_matches(
    refused: str, emptied: str, expected: list[str]
) -> None:
    def validator(match: Match) -> bool:
        raw = match.raw
        if raw == emptied:
            match.end = match.start
        return raw != refused

    rebulk = Rebulk()
    rebulk.chain().regex(r"\d", name="digit", validator=validator).repeater("*").string("x")

    (match,) = rebulk.matches("123x")
    assert match.end == 4
    assert [m.value for m in match.children.named("digit")] == expected


@pytest.mark.parametrize("options", [{}, {"post_processor": lambda matches, pattern: matches}])
def test_chain_optional_first_part_is_a_chain(options: dict[str, Any]) -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain(**options).regex(r"\d").repeater("?").string("a").close()
    outer._chain.parts[0].repeater("?")
    outer.string("b")

    assert [m.span for m in rebulk.matches("b a ab 1b 1ab")] == [(0, 1), (4, 6), (8, 9), (10, 13)]


def test_chain_optional_first_part_is_a_chain_found_inside_a_refused_attempt() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"\d\d").string("x").close()
    outer._chain.parts[0].repeater("?")
    outer.regex(r"\d")

    assert [m.span for m in rebulk.matches("123x4")] == [(0, 1), (1, 5)]


def _find_after_dash(string: str) -> tuple[int, int] | None:
    dash = string.find("-a")
    return (dash + 1, dash + 2) if dash >= 0 else None


def _find_at_start(string: str) -> tuple[int, int] | None:
    return (0, 1) if string.startswith("a") else None


@pytest.mark.parametrize("options", [{}, {"post_processor": lambda matches, pattern: matches}])
@pytest.mark.parametrize(
    ("function", "input_string", "expected"),
    [(_find_after_dash, "b-ab", [(0, 1), (2, 4)]), (_find_at_start, "bab", [(0, 1), (1, 3)])],
)
def test_chain_optional_first_part_is_a_function(
    function: Callable[[str], tuple[int, int] | None],
    input_string: str,
    expected: list[tuple[int, int]],
    options: dict[str, Any],
) -> None:
    rebulk = Rebulk()
    rebulk.chain().functional(function, **options).repeater("?").string("b")

    assert [m.span for m in rebulk.matches(input_string)] == expected


def _find_from_right_to_left(string: str) -> list[tuple[int, int]]:
    return [match.span() for match in re.finditer("a", string)][::-1]


def _find_longest_first(string: str) -> list[tuple[int, int]]:
    return sorted((match.span() for match in re.finditer("long|a", string)), key=lambda span: span[0] - span[1])


@pytest.mark.parametrize(
    ("function", "repeater", "input_string", "expected"),
    [
        (_find_from_right_to_left, "*", "aab b ab", [(0, 3), (4, 5), (6, 8)]),
        (_find_from_right_to_left, "?", "aab", [(1, 3)]),
        (_find_longest_first, "?", "ab longb", [(0, 2), (3, 8)]),
        (_find_longest_first, "*", "alongb", [(0, 6)]),
        (
            lambda string: [(0, 1), (0, 2), (2, 3), (3, 4)] if string.startswith("aaaa") else [],
            "*",
            "aaaab",
            [(0, 5)],
        ),
    ],
)
def test_chain_optional_first_part_is_a_function_returning_matches_in_any_order(
    function: Callable[[str], list[tuple[int, int]]],
    repeater: str,
    input_string: str,
    expected: list[tuple[int, int]],
) -> None:
    rebulk = Rebulk()
    rebulk.chain().functional(function).repeater(repeater).string("b")

    assert [m.span for m in rebulk.matches(input_string)] == expected


def test_chain_optional_first_part_processes_the_matches_of_a_function_in_its_order() -> None:
    processed: list[tuple[int, int]] = []

    def processor(match: Match) -> Match:
        processed.append(match.span)
        return match

    rebulk = Rebulk()
    rebulk.chain().functional(_find_from_right_to_left, pre_match_processor=processor).repeater("*").string("b")

    assert rebulk.matches("aab")
    assert processed[:2] == [(1, 2), (0, 1)]


@pytest.mark.parametrize("options", [{}, {"post_processor": lambda matches, pattern: matches}])
def test_chain_optional_first_part_calls_each_of_its_functions_the_same_number_of_times(
    options: dict[str, Any],
) -> None:
    called = {"1": 0, "2": 0}

    def find(digit: str, string: str) -> list[tuple[int, int]]:
        called[digit] += 1
        return [match.span() for match in re.finditer(digit, string)]

    rebulk = Rebulk()
    rebulk.chain().functional(partial(find, "1"), partial(find, "2"), **options).repeater("?").string("x")

    assert [m.span for m in rebulk.matches("1x")] == [(0, 2)]
    assert called == {"1": 2, "2": 2}


def test_chain_optional_part_is_found_before_the_end_of_a_refused_attempt() -> None:
    def function(string: str) -> list[tuple[int, int]]:
        return [(0, 1), (1, 2)] if string.startswith("a") else []

    rebulk = Rebulk()
    rebulk.chain().functional(function).repeater("*").string("c").repeater("?").string("cz")

    assert [m.span for m in rebulk.matches("accz")] == [(1, 4)]


def _count_optional_first_part_calls(length: int, nested: bool, text: str) -> tuple[int, int]:
    validated = 0

    def validator(match: Match) -> bool:
        nonlocal validated
        validated += 1
        return True

    rebulk = Rebulk().defaults(validator=validator)
    chain: Any = rebulk.chain()
    if nested:
        chain.chain().defaults(validator=validator).string("a").string("x")
    else:
        chain.string("a")
    chain._chain.parts[0].repeater("?")
    chain.string("b")

    return len(rebulk.matches(text * length)), validated


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(("text", "kept"), [("b ", 1), ("a b ", 1), ("a ", 0), ("a", 0)])
def test_chain_calls_grow_with_its_string_when_its_first_part_is_optional(nested: bool, text: str, kept: int) -> None:
    matches, validated = _count_optional_first_part_calls(50, nested, text)
    assert matches == 50 * kept
    assert validated

    assert _count_optional_first_part_calls(200, nested, text) == (4 * matches, 4 * validated)


def test_chain_searches_a_distant_optional_first_part_once() -> None:
    searched: list[int] = []

    class CountingPattern(RePattern):
        def _match_from(
            self, pattern: Any, input_string: str, start: int, context: dict[str, Any] | None
        ) -> Iterator[Match]:
            searched.append(start)
            return super()._match_from(pattern, input_string, start, context)

    rebulk = Rebulk()
    part = rebulk.chain().string("a").repeater("?")
    part.pattern = CountingPattern("a")
    part.string("b")

    assert len(rebulk.matches("b " * 50 + "ab")) == 51
    assert searched == [0, 100]


def test_nested_chain_with_an_overridden_match_goes_on_from_the_raw_end_of_its_last_part() -> None:
    nested = _OverridingChain(name="part")
    nested.parts = Rebulk().chain().regex(r"\d-?", validator=_consume_dash)._chain.parts
    rebulk = Rebulk()
    outer = rebulk.chain().string("ab")
    outer.string("1").pattern = nested
    outer.string("x")

    assert [m.span for m in rebulk.matches("ab1-x")] == [(0, 5)]


def test_nested_chain_without_raw_end_goes_on_from_its_end() -> None:
    rebulk = Rebulk()
    outer = rebulk.chain()
    outer.chain().regex(r"(?P<digit>\d)-?", children=True)
    outer.string("-x")

    assert [m.span for m in rebulk.matches("1-x")] == [(0, 3)]


def _trim_dashes(match: Match) -> bool:
    start, end = match.span
    match.raw_start, match.raw_end = start, end
    match.start += 1
    match.end -= 1
    return True


def test_chain_part_raw_positions_are_in_the_whole_string() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("ab").regex(r"-\d-", name="digit", validator=_trim_dashes)

    (match,) = rebulk.matches("ab-1-")
    (digit,) = match.children.named("digit")
    assert digit.span == (3, 4)
    assert (digit.raw_start, digit.raw_end) == (2, 5)


def test_chain_part_child_raw_positions_are_in_the_whole_string() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("ab").regex(
        r"x(?P<digit>-\d-)", validator={"digit": _trim_dashes}, validate_all=True, children=True
    )

    (match,) = rebulk.matches("abx-1-")
    (digit,) = match.children.named("digit")
    assert digit.span == (4, 5)
    assert (digit.raw_start, digit.raw_end) == (3, 6)


def test_nested_chain_part_raw_positions_are_in_the_whole_string() -> None:
    rebulk = Rebulk()
    rebulk.chain().string("ab").chain().string("cd").regex(r"-\d-", name="digit", validator=_trim_dashes)

    (match,) = rebulk.matches("abcd-1-")
    (digit,) = match.children.named("digit")
    assert digit.span == (5, 6)
    assert (digit.raw_start, digit.raw_end) == (4, 7)
