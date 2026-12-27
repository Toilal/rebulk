#!/usr/bin/env python

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from ..formatters import formatters
from ..key import Key
from ..match import Markers, Match, Matches
from ..pattern import RePattern, StringPattern
from ..rebulk import Rebulk
from ..rules import AppendMatch, RemoveMatch

if TYPE_CHECKING:
    from collections.abc import Callable

    from typing_extensions import assert_type


@dataclass
class _AbsentField:
    absent: int = 0


class TestMatchClass:
    def test_repr(self) -> None:
        match1 = Match(1, 3, value="es")

        assert repr(match1) == "<es:(1, 3)>"

        match2 = Match(0, 4, value="test", private=True, name="abc", tags=["one", "two"])

        assert repr(match2) == "<test:(0, 4)+private+name=abc+tags=['one', 'two']>"

    def test_names(self) -> None:
        parent = Match(0, 10, name="test")
        parent.children.append(Match(0, 10, name="child1", parent=parent))
        parent.children.append(Match(0, 10, name="child2", parent=parent))

        assert set(parent.names) == {"child1", "child2"}

    def test_equality(self) -> None:
        match1 = Match(1, 3, value="es")
        match2 = Match(1, 3, value="es")

        other = object()

        assert hash(match1) == hash(match2)
        assert hash(match1) != hash(other)

        assert match1 == match2
        assert match1 != other

    def test_inequality(self) -> None:
        match1 = Match(0, 2, value="te")
        match2 = Match(2, 4, value="st")
        match3 = Match(0, 2, value="other")

        other = object()

        assert hash(match1) != hash(match2)
        # same span, different value: hashes collide (hash must not depend on the
        # mutable value); equality still tells them apart below.
        assert hash(match1) == hash(match3)

        assert match1 != other
        assert match1 != match2
        assert match1 != match3

    def test_hash_is_stable_under_value_mutation(self) -> None:
        match = Match(1, 3, value="es")
        bucket = {match}

        match.value = "changed"

        # The hash must not change when the value is mutated, so the match stays
        # findable in the set it was added to.
        assert match in bucket

    def test_length(self) -> None:
        match1 = Match(0, 4, value="test")
        match2 = Match(0, 2, value="spanIsUsed")

        assert len(match1) == 4
        assert len(match2) == 2

    def test_compare(self) -> None:
        match1 = Match(0, 2, value="te")
        match2 = Match(2, 4, value="st")

        other = object()

        assert match1 < match2
        assert match1 <= match2

        assert match2 > match1
        assert match2 >= match1

        with pytest.raises(TypeError):
            match1 < other  # noqa: B015

        with pytest.raises(TypeError):
            match1 <= other  # noqa: B015

        with pytest.raises(TypeError):
            match1 > other  # noqa: B015

        with pytest.raises(TypeError):
            match1 >= other  # noqa: B015

    def test_value(self) -> None:
        match1 = Match(1, 3)
        match1.value = "test"

        assert match1.value == "test"

    @pytest.mark.parametrize("value", [0, False, ""])
    def test_false_value(self, value: Any) -> None:
        match = Match(0, 1, input_string="x", formatter=str.upper)
        match.value = value

        assert match.value is value
        assert match.has_literal_value
        assert Match(0, 1, value=value, input_string="x").value is value

    @pytest.mark.parametrize(("formatter", "expected"), [(None, "x"), (str.upper, "X")])
    def test_none_value(self, formatter: Any, expected: str) -> None:
        match = Match(0, 1, value=0, input_string="x", formatter=formatter)
        match.value = None

        assert match.value == expected
        assert not match.has_literal_value

    def test_tags_are_not_shared(self) -> None:
        tags = ["base"]
        match1 = Match(1, 3, tags=tags)
        match2 = Match(4, 6, tags=tags)

        assert match1.tags is not tags
        assert match1.tags is not match2.tags

        match1.tags.append("extra")

        assert match1.tags == ["base", "extra"]
        assert match2.tags == ["base"]
        assert tags == ["base"]

    def test_tags_from_tuple(self) -> None:
        match = Match(1, 3, tags=("a", "b"))  # type: ignore[arg-type]
        match.tags.append("c")

        assert match.tags == ["a", "b", "c"]

    def test_copy_does_not_share_tags(self) -> None:
        match = Match(1, 3, name="name", tags=["base"])
        clone = copy.copy(match)

        assert clone == match
        assert clone.name == "name"
        assert clone.tags is not match.tags

        clone.tags.append("extra")

        assert match.tags == ["base"]
        assert clone.tags == ["base", "extra"]


class TestMatchesClass:
    match1 = Match(0, 2, value="te", name="start")
    match2 = Match(2, 3, value="s", tags="tag1")  # type: ignore[arg-type]
    match3 = Match(3, 4, value="t", tags=["tag1", "tag2"])
    match4 = Match(2, 4, value="st", name="end")

    def test_tag(self) -> None:
        matches = Matches()
        matches.append(self.match1)
        matches.append(self.match2)
        matches.append(self.match3)
        matches.append(self.match4)

        assert "start" in matches.names
        assert "end" in matches.names

        assert "tag1" in matches.tags
        assert "tag2" in matches.tags

        assert self.match3.tagged("tag1")
        assert not self.match3.tagged("start")

        tag1 = matches.tagged("tag1")
        assert len(tag1) == 2
        assert tag1[0] == self.match2
        assert tag1[1] == self.match3

        tag2 = matches.tagged("tag2")
        assert len(tag2) == 1
        assert tag2[0] == self.match3

        start = matches.named("start")
        assert len(start) == 1
        assert start[0] == self.match1

        end = matches.named("end")
        assert len(end) == 1
        assert end[0] == self.match4

    @pytest.mark.parametrize(
        "look_up",
        [
            lambda matches: matches.named("absent"),
            lambda matches: matches[Key("absent", int)],
            lambda matches: matches.all(Key("absent", int)),
            lambda matches: matches.to(_AbsentField),
            lambda matches: matches.tagged("absent"),
        ],
        ids=["named", "key", "all", "to", "tagged"],
    )
    def test_looking_up_an_absent_entry_does_not_add_it(self, look_up: Callable[[Matches], object]) -> None:
        matches = Matches([Match(0, 1, name="name", tags=["tag"])])

        look_up(matches)

        assert list(matches.names) == ["name"]
        assert list(matches.tags) == ["tag"]

    def test_removing_the_last_match_of_a_name_and_a_tag(self) -> None:
        last = Match(1, 2, name="last", tags=["last"])
        matches = Matches([Match(0, 1, name="kept", tags=["kept"]), last])
        assert list(matches.names) == list(matches.tags) == ["kept", "last"]

        matches.remove(last)

        assert list(matches.names) == list(matches.tags) == ["kept"]

    def test_base(self) -> None:
        matches = Matches()
        matches.append(self.match1)

        assert len(matches) == 1
        assert repr(matches) == repr([self.match1])
        assert list(matches.starting(0)) == [self.match1]
        assert list(matches.ending(2)) == [self.match1]

        matches.append(self.match2)
        matches.append(self.match3)
        matches.append(self.match4)

        assert len(matches) == 4
        assert list(matches.starting(2)) == [self.match2, self.match4]
        assert list(matches.starting(3)) == [self.match3]
        assert list(matches.ending(3)) == [self.match2]
        assert list(matches.ending(4)) == [self.match3, self.match4]
        assert list(matches.range()) == [self.match1, self.match2, self.match4, self.match3]
        assert list(matches.range(0)) == [self.match1, self.match2, self.match4, self.match3]
        assert list(matches.range(0, 3)) == [self.match1, self.match2, self.match4]
        assert list(matches.range(2, 3)) == [self.match2, self.match4]
        assert list(matches.range(3, 4)) == [self.match4, self.match3]

        matches.remove(self.match1)
        assert len(matches) == 3
        assert len(matches.starting(0)) == 0
        assert len(matches.ending(2)) == 0

        matches.clear()

        assert len(matches) == 0
        assert len(matches.starting(0)) == 0
        assert len(matches.starting(2)) == 0
        assert len(matches.starting(3)) == 0
        assert len(matches.ending(2)) == 0
        assert len(matches.ending(3)) == 0
        assert len(matches.ending(4)) == 0

    def test_get_slices(self) -> None:
        matches = Matches()
        matches.append(self.match1)
        matches.append(self.match2)
        matches.append(self.match3)
        matches.append(self.match4)

        slice_matches = matches[1:3]

        assert isinstance(slice_matches, Matches)

        assert len(slice_matches) == 2
        assert slice_matches[0] == self.match2
        assert slice_matches[1] == self.match3

    def test_get_slices_of_markers(self) -> None:
        markers = Matches().markers
        first, second, third = (Match(start, start + 1, marker=True) for start in range(3))
        markers.extend([first, second, third])

        slice_markers = markers[1:]

        assert isinstance(slice_markers, Markers)
        assert list(slice_markers) == [second, third]

    def test_markers_constructor(self) -> None:
        marker = Match(0, 1, marker=True)

        markers = Markers([marker], "abc")

        assert list(markers) == markers.at_index(0) == [marker]
        assert markers.input_string == "abc"
        with pytest.raises(AssertionError):
            Markers([Match(0, 1)], "abc")

    @pytest.mark.parametrize("looked_up", [True, False])
    @pytest.mark.parametrize("marker", [True, False])
    @pytest.mark.parametrize(
        "add",
        [
            lambda matches, refused, accepted: matches.append(refused),
            lambda matches, refused, accepted: matches.insert(0, refused),
            lambda matches, refused, accepted: matches.__setitem__(0, refused),
            lambda matches, refused, accepted: matches.__setitem__(slice(0, 1), [accepted, refused]),
        ],
        ids=["append", "insert", "index", "slice"],
    )
    def test_refused_match(
        self, add: Callable[[Matches | Markers, Match, Match], None], marker: bool, looked_up: bool
    ) -> None:
        first, second = Match(0, 2, marker=marker), Match(2, 4, marker=marker)
        accepted, refused = Match(4, 6, marker=marker), Match(6, 8, marker=not marker)
        matches = Markers([first, second]) if marker else Matches([first, second])
        if looked_up:
            assert matches.at_index(0) == [first]

        with pytest.raises(AssertionError, match="should not be added"):
            add(matches, refused, accepted)

        assert list(matches) == [first, second]
        assert [matches.at_index(index) for index in (0, 2, 4, 6)] == [[first], [second], [], []]

    def test_remove_slices(self) -> None:
        matches = Matches()
        matches.append(self.match1)
        matches.append(self.match2)
        matches.append(self.match3)
        matches.append(self.match4)

        del matches[1:3]

        assert len(matches) == 2
        assert matches[0] == self.match1
        assert matches[1] == self.match4

    def test_set_slices(self) -> None:
        matches = Matches()
        matches.append(self.match1)
        matches.append(self.match2)
        matches.append(self.match3)
        matches.append(self.match4)

        matches[1:3] = self.match1, self.match4

        assert len(matches) == 4
        assert matches[0] == self.match1
        assert matches[1] == self.match1
        assert matches[2] == self.match4
        assert matches[3] == self.match4

    def test_set_index(self) -> None:
        matches = Matches()
        matches.append(self.match1)
        matches.append(self.match2)
        matches.append(self.match3)

        matches[1] = self.match4

        assert len(matches) == 3
        assert matches[0] == self.match1
        assert matches[1] == self.match4
        assert matches[2] == self.match3

    def test_lookups_after_an_addition(self) -> None:
        kept = Match(0, 2, name="kept", tags=["kept"])
        added = Match(3, 5, name="new", tags=["new"])
        matches = Matches([kept])
        self._look_up(matches)
        assert matches.max_end == 2

        matches.append(added)

        assert matches.max_end == 5
        assert matches.named("new") == matches.tagged("new") == [added]
        assert matches.starting(3) == matches.ending(5) == matches.at_index(4) == [added]

    def test_lookups_after_an_insertion_before_others(self) -> None:
        first, last, inserted = (Match(0, 2, value=value, name="name", tags=["tag"]) for value in "abc")
        for index, expected in (
            (0, [inserted, first, last]),
            (-1, [first, inserted, last]),
            (2, [first, last, inserted]),
        ):
            matches = Matches([first, last])
            self._look_up(matches)

            matches.insert(index, inserted)

            assert list(matches) == expected
            assert matches.named("name") == matches.tagged("tag") == expected
            assert matches.starting(0) == matches.ending(2) == matches.at_index(1) == expected

    def test_appending_does_not_build_the_lookups_again(self) -> None:
        matches = Matches([Match(0, 2, name="kept", tags=["kept"])])

        def lookups() -> list[int]:
            return [
                id(lookup)
                for lookup in (
                    matches._name_dict,
                    matches._tag_dict,
                    matches._start_dict,
                    matches._end_dict,
                    matches._index_dict,
                )
            ]

        built = lookups()

        matches.append(Match(3, 5))
        matches.extend([Match(5, 6), Match(6, 7)])

        assert lookups() == built

    @pytest.mark.parametrize("index", [1, slice(1, 2)])
    def test_lookups_after_a_replacement(self, index: int | slice) -> None:
        kept = Match(0, 2, name="kept", tags=["kept"])
        replaced = Match(2, 6, name="old", tags=["old"])
        added = Match(3, 5, name="new", tags=["new"])
        matches = Matches([kept, replaced])
        self._look_up(matches)

        if isinstance(index, slice):
            matches[index] = iter([added])
        else:
            matches[index] = added

        assert list(matches) == [kept, added]
        assert matches.max_end == 5
        assert list(matches.names) == ["kept", "new"]
        assert list(matches.tags) == ["kept", "new"]
        assert matches.named("old") == matches.tagged("old") == []
        assert matches.starting(2) == matches.ending(6) == matches.at_index(2) == []
        assert matches.named("new") == matches.tagged("new") == [added]
        assert matches.starting(3) == matches.ending(5) == matches.at_index(4) == [added]
        assert [hole.span for hole in matches.holes()] == [(2, 3)]

    def test_remove_a_match_changed_after_a_lookup(self) -> None:
        kept = Match(0, 2, name="kept", tags=["kept"])
        changed = Match(2, 5, name="old", tags=["old"])
        matches = Matches([kept, changed])
        self._look_up(matches)

        changed.start, changed.end, changed.name, changed.tags = 3, 4, "new", ["new"]
        matches.remove(changed)

        assert list(matches) == [kept]
        assert matches.max_end == 2
        assert list(matches.names) == ["kept"]
        assert list(matches.tags) == ["kept"]
        for name in "old", "new":
            assert matches.named(name) == matches.tagged(name) == []
        for index in range(2, 6):
            assert matches.starting(index) == matches.ending(index + 1) == matches.at_index(index) == []

    def test_remove_the_match_itself_before_an_equal_one(self) -> None:
        first, second = Match(0, 2, tags=["a"]), Match(0, 2, tags=["b"])
        matches = Matches([first, second])

        matches.remove(second)
        assert len(matches) == 1
        assert matches[0] is first

        matches.remove(second)
        assert not matches
        with pytest.raises(ValueError):  # noqa: PT011
            matches.remove(second)

    def test_max_end_after_a_removal(self) -> None:
        matches = Matches([Match(0, 2), Match(1, 3), Match(4, 6)])

        matches.remove(matches[2])
        assert matches.max_end == 3

        matches.append(Match(3, 5))
        assert matches.max_end == 5

        del matches[:]
        assert matches.max_end == 0

    def test_position_lookups_of_a_match_moved_before_any_lookup(self) -> None:
        first, moved = Match(0, 1), Match(0, 2)
        matches = Matches([first, moved])

        moved.start, moved.end = 4, 6

        assert matches.next(first) == [moved]
        assert matches.range() == [first, moved]
        assert [hole.span for hole in matches.holes()] == [(1, 4)]
        assert matches.max_end == 6

    def test_changing_the_result_of_at_index_leaves_the_matches_unchanged(self) -> None:
        match = Match(3, 5)
        matches = Matches([match], "abcdefg")

        matches.at_index(3).clear()

        assert matches.at_index(3) == [match]
        assert [hole.span for hole in matches.holes()] == [(0, 3), (5, 7)]

    def test_conflicting_of_a_match_moved_after_a_lookup(self) -> None:
        moved, other = Match(0, 2), Match(3, 5)
        matches = Matches([moved, other])
        assert matches.at_index(0) == [moved]

        moved.start, moved.end = 4, 6

        assert matches.conflicting(moved) == [other]

    def test_conflicting_of_a_match_that_is_not_in_the_matches(self) -> None:
        before, across, after = Match(0, 2), Match(1, 4), Match(6, 8)
        matches = Matches([before, across, after])

        assert matches.conflicting(Match(1, 3)) == [before, across]
        assert matches.conflicting(Match(4, 6)) == []

    def test_conflicting_of_an_empty_match(self) -> None:
        matches = Matches([Match(0, 2), Match(1, 1)])

        assert matches.conflicting(Match(1, 1)) == []

    def test_conflicting_leaves_out_equal_matches(self) -> None:
        match, equal, other = Match(0, 2), Match(0, 2), Match(1, 3)
        matches = Matches([match, equal, other])

        assert matches.conflicting(match) == [other]

    def test_conflicting_leaves_out_a_match_whose_value_differs_from_itself(self) -> None:
        match, other = Match(0, 3, value=float("nan")), Match(2, 4)
        matches = Matches([match, other])

        assert matches.conflicting(match) == [other]

    def test_conflicting_does_not_format_a_match_without_conflict(self) -> None:
        formatted: list[str] = []
        match = Match(0, 3, formatter=formatted.append, input_string="abc")
        matches = Matches([match])

        assert matches.conflicting(match) == []
        assert formatted == []

    @pytest.mark.parametrize(("accepted", "expected"), [("a", 0), ("b", 1), ("ab", 0)])
    def test_predicate_chooses_between_equal_matches(self, accepted: str, expected: int) -> None:
        equal = [Match(1, 3, tags=["a"]), Match(1, 3, tags=["b"])]
        wide, last = Match(0, 3), Match(2, 5)
        matches = Matches([*equal, wide, last])

        def accepts(match: Match) -> bool:
            return any(tag in accepted for tag in match.tags)

        for found in (
            matches.conflicting(last, accepts),
            matches.at_span((0, 3), accepts),
            matches.at_match(wide, accepts),
        ):
            assert len(found) == 1
            assert found[0] is equal[expected]

        assert matches.conflicting(last, accepts, 0) is equal[expected]
        assert matches.at_span((0, 3), accepts, 0) is equal[expected]
        assert matches.at_match(wide, accepts, 0) is equal[expected]
        assert matches.conflicting(last, accepts, 1) is None

    def test_equal_matches_without_a_predicate(self) -> None:
        first, second = Match(1, 3, tags=["a"]), Match(1, 3, tags=["b"])
        wide, last = Match(0, 3), Match(2, 5)
        matches = Matches([first, second, wide, last])

        assert [id(match) for match in matches.conflicting(last)] == [id(first), id(wide)]
        assert matches.conflicting(last, 0) is first
        assert matches.conflicting(last, 1) is wide
        assert matches.conflicting(last, index=1) is wide
        assert matches.conflicting(last, 2) is None

        assert [id(match) for match in matches.at_span((0, 3))] == [id(wide), id(first), id(last)]
        assert matches.at_span((0, 3), 1) is first
        assert matches.at_span((0, 3), 2) is last
        assert matches.at_span((0, 3), 3) is None
        assert [id(match) for match in matches.at_span((1, 3))] == [id(first), id(second), id(wide), id(last)]

    def test_at_an_empty_span(self) -> None:
        before, across, after = Match(0, 3), Match(2, 5), Match(3, 6)
        matches = Matches([before, across, after])

        assert matches.at_span((3, 3)) == matches.at_match(Match(3, 3)) == [across, after]
        assert matches.at_span((0, 0)) == [before]
        assert matches.at_span((6, 6)) == []
        assert matches.at_span((2, 4)) == matches.at_match(Match(2, 4)) == [before, across, after]

    def test_conflicting_asks_its_predicate_once_about_each_other_match(self) -> None:
        first, second, last = Match(0, 4), Match(0, 4), Match(1, 5)
        matches = Matches([first, second, last])
        asked: list[int] = []

        assert matches.conflicting(last, lambda match: asked.append(id(match))) == []
        assert asked == [id(first), id(second)]

    def test_conflicting_gives_once_the_equal_matches_of_each_span_in_their_order(self) -> None:
        named, equal, unnamed = Match(1, 3, name="a"), Match(1, 3, name="a", tags=["equal"]), Match(1, 3)
        longer, start, covering = Match(1, 4), Match(0, 2), Match(0, 5)
        matches = Matches([longer, named, unnamed, covering, equal, start])

        found = matches.conflicting(covering)
        accepted = matches.conflicting(covering, lambda match: match.name != "a" or bool(match.tags))

        assert [id(match) for match in found] == [id(start), id(longer), id(named), id(unnamed)]
        assert [id(match) for match in accepted] == [id(start), id(longer), id(unnamed), id(equal)]

    def test_conflicting_compares_matches_in_proportion_to_their_number(self, monkeypatch: pytest.MonkeyPatch) -> None:
        compared = 0
        equal = Match.__eq__

        def counting_equal(match: Match, other: object) -> bool:
            nonlocal compared
            compared += 1
            return equal(match, other)

        def count(length: int) -> int:
            nonlocal compared
            compared = 0
            # Two equal matches at each position, so that some are compared.
            matches = Matches([Match(position, position + 1) for position in range(length) for _ in range(2)])
            assert len(matches.conflicting(Match(0, length))) == length
            return compared

        monkeypatch.setattr(Match, "__eq__", counting_equal)

        assert 0 < count(100) <= 2 * 100
        assert count(200) <= 2 * count(100)

    @pytest.mark.parametrize(
        "lookup",
        [
            lambda length: (Matches([Match(i, i + 1) for i in range(length)]).chain_before(length, ""), length),
            lambda length: (Matches([Match(i, i + 1) for i in range(length)]).chain_after(0, ""), length),
            lambda length: (
                Matches([Match(i, 9 + 2 * length - i) for i in range(length)]).at_span((length, 9 + length)),
                length,
            ),
            lambda length: (
                Matches([Match(0, 5, name=str(i)) for i in range(length)]).conflicting(Match(0, 9)),
                length,
            ),
            lambda length: (Matches([Match(0, 5, value=i) for i in range(length)]).conflicting(Match(0, 9)), length),
            lambda length: (
                Matches([Match(0, 5, parent=Match(0, 5 + i)) for i in range(length)]).conflicting(Match(0, 9)),
                length,
            ),
            lambda length: (
                Matches([Match(0, 5, parent=Match(0, 5, name=str(i))) for i in range(length)]).conflicting(Match(0, 9)),
                length,
            ),
            lambda length: (
                Matches([Match(0, 5, parent=Match(0, 5, value=i)) for i in range(length)]).conflicting(Match(0, 9)),
                length,
            ),
            lambda length: (
                Matches(
                    [Match(0, 5, parent=Match(0, 5, parent=Match(0, 5, value=i))) for i in range(length)]
                ).conflicting(Match(0, 9)),
                length,
            ),
        ],
        ids=[
            "chain_before",
            "chain_after",
            "at_span",
            "names",
            "values",
            "parents",
            "parent names",
            "parent values",
            "grandparents",
        ],
    )
    def test_lookups_compare_matches_in_proportion_to_their_number(
        self, monkeypatch: pytest.MonkeyPatch, lookup: Callable[[int], tuple[list[Match], int]]
    ) -> None:
        compared = 0
        equal = Match.__eq__

        def counting_equal(match: Match, other: object) -> bool:
            nonlocal compared
            compared += 1
            return equal(match, other)

        monkeypatch.setattr(Match, "__eq__", counting_equal)
        for length in (100, 200):
            compared = 0
            found, expected = lookup(length)
            assert len(found) == expected
            assert compared <= 2 * length

    @pytest.mark.parametrize(
        ("first", "second", "equal"),
        [
            ("a", "a", True),
            ("a", "b", False),
            (1, 1.0, True),
            ([1], [1], True),
            ([1], [2], False),
            ({1}, frozenset({1}), True),
            (frozenset({1}), {1}, True),
            (float("nan"), float("nan"), False),
            (memoryview(bytearray(b"a")), memoryview(bytearray(b"a")), True),
            (memoryview(bytearray(b"a")), memoryview(b"a"), True),
            (memoryview(bytearray(b"a")), memoryview(bytearray(b"b")), False),
        ],
    )
    def test_lookups_leave_out_a_match_whose_value_equals_another(self, first: Any, second: Any, equal: bool) -> None:
        # The two matches are met at different positions of the chain, or at both ends of the span.
        held, other, wide = Match(1, 3, value=first), Match(1, 3, value=second), Match(0, 4)
        matches = Matches([held, other], "abcd")
        expected = [id(held)] if equal else [id(held), id(other)]

        assert [id(match) for match in matches.conflicting(wide)] == expected
        assert [id(match) for match in matches.chain_before(3, "")] == expected
        assert [id(match) for match in matches.chain_after(1, "")] == expected
        assert [id(match) for match in matches.at_span((0, 3))] == expected

    def test_lookups_leave_out_a_match_met_again_whose_value_differs_from_itself(self) -> None:
        # Values kept alive have hashes of their own.
        values: list[float] = []

        def not_a_number(raw: str | None) -> float:
            values.append(float("nan"))
            return values[-1]

        match = Match(0, 3, formatter=not_a_number, input_string="abc")
        matches = Matches([match], "abc")

        assert [id(found) for found in matches.chain_before(3, "")] == [id(match)]
        assert [id(found) for found in matches.chain_after(0, "")] == [id(match)]
        assert [id(found) for found in matches.at_span((0, 3))] == [id(match)]

    def test_chain_lookups_compare_once_a_match_equal_to_another(self) -> None:
        formatted: list[str | None] = []

        def formatter(raw: str | None) -> str | None:
            formatted.append(raw)
            return raw

        text = "a" * 100
        matches = Matches([Match(0, 100, formatter=formatter, input_string=text) for _ in range(2)], text)

        assert len(matches.chain_after(0, "")) == 1
        assert len(matches.chain_before(100, "")) == 1
        assert len(formatted) <= 10

    def test_lookups_compare_the_names_and_the_parents(self) -> None:
        parents = [Match(0, 5, value="a"), Match(0, 5, value="b"), Match(0, 5, value="a")]
        by_parent = [Match(1, 3, parent=parent) for parent in parents]
        named = [Match(1, 3, name=name) for name in ("a", "b", "a")]

        assert [id(match) for match in Matches(by_parent).conflicting(Match(0, 9))] == [id(m) for m in by_parent[:2]]
        assert [id(match) for match in Matches(named).conflicting(Match(0, 9))] == [id(m) for m in named[:2]]

    def test_lookups_do_not_format_matches_with_nothing_to_compare_with(self) -> None:
        formatted: list[str | None] = []

        def match(start: int, name: str) -> Match:
            return Match(start, start + 1, name=name, formatter=formatted.append, input_string="abc")

        matches = Matches([match(0, "a"), match(0, "b"), match(1, "a")], "abc")

        assert len(matches.conflicting(Match(0, 3))) == 3
        assert len(matches.chain_before(3, "c")) == len(matches.chain_after(0, "c")) == 3
        assert len(matches.at_span((0, 2))) == 3
        assert formatted == []

    def test_reversing_and_clearing_do_not_read_every_match_at_each_step(self) -> None:
        read = 0

        class CountedMatch(Match):
            def __getattribute__(self, name: str) -> Any:
                nonlocal read
                read += name == "end"
                return super().__getattribute__(name)

        matches = Matches([CountedMatch(i, i + 1) for i in range(20)])
        assert matches.max_end == 20
        read = 0

        matches.reverse()
        assert [match.start for match in matches] == list(reversed(range(20)))
        matches.clear()

        assert not matches
        assert read == 0

    @staticmethod
    def _look_up(matches: Matches) -> None:
        assert matches.names
        assert matches.tags
        assert matches.starting(0)
        assert matches.ending(2)
        assert matches.at_index(0)

    def test_constructor(self) -> None:
        matches = Matches([self.match1, self.match2, self.match3, self.match4])

        assert len(matches) == 4
        assert list(matches.starting(0)) == [self.match1]
        assert list(matches.ending(2)) == [self.match1]
        assert list(matches.starting(2)) == [self.match2, self.match4]
        assert list(matches.starting(3)) == [self.match3]
        assert list(matches.ending(3)) == [self.match2]
        assert list(matches.ending(4)) == [self.match3, self.match4]

    def test_constructor_kwargs(self) -> None:
        matches = Matches([self.match1, self.match2, self.match3, self.match4], input_string="test")

        assert len(matches) == 4
        assert matches.input_string == "test"
        assert list(matches.starting(0)) == [self.match1]
        assert list(matches.ending(2)) == [self.match1]
        assert list(matches.starting(2)) == [self.match2, self.match4]
        assert list(matches.starting(3)) == [self.match3]
        assert list(matches.ending(3)) == [self.match2]
        assert list(matches.ending(4)) == [self.match3, self.match4]

    def test_crop(self) -> None:
        input_string = "abcdefghijklmnopqrstuvwxyz"

        match1 = Match(1, 10, input_string=input_string)
        match2 = Match(0, 2, input_string=input_string)
        match3 = Match(8, 15, input_string=input_string)

        ret = match1.crop([match2, match3.span])

        assert len(ret) == 1

        assert ret[0].span == (2, 8)
        assert ret[0].value == "cdefgh"

        ret = match1.crop((1, 10))
        assert len(ret) == 0

        ret = match1.crop((1, 3))
        assert len(ret) == 1
        assert ret[0].span == (3, 10)

        ret = match1.crop((7, 10))
        assert len(ret) == 1
        assert ret[0].span == (1, 7)

        ret = match1.crop((0, 12))
        assert len(ret) == 0

        ret = match1.crop((4, 6))
        assert len(ret) == 2

        assert ret[0].span == (1, 4)
        assert ret[1].span == (6, 10)

        ret = match1.crop([(3, 5), (7, 9)])
        assert len(ret) == 3

        assert ret[0].span == (1, 3)
        assert ret[1].span == (5, 7)
        assert ret[2].span == (9, 10)

    def test_split(self) -> None:
        input_string = "123 +word1  -  word2  + word3  456"
        match = Match(3, len(input_string) - 3, input_string=input_string)
        splitted = match.split(" -+")

        assert len(splitted) == 3
        assert [split.value for split in splitted] == ["word1", "word2", "word3"]


class TestMaches:
    def test_names(self) -> None:
        input_string = "One Two Three"

        matches = Matches()

        matches.extend(StringPattern("One", name="1-str", tags=["One", "str"]).matches(input_string))
        matches.extend(RePattern("One", name="1-re", tags=["One", "re"]).matches(input_string))
        matches.extend(StringPattern("Two", name="2-str", tags=["Two", "str"]).matches(input_string))
        matches.extend(RePattern("Two", name="2-re", tags=["Two", "re"]).matches(input_string))
        matches.extend(StringPattern("Three", name="3-str", tags=["Three", "str"]).matches(input_string))
        matches.extend(RePattern("Three", name="3-re", tags=["Three", "re"]).matches(input_string))

        assert set(matches.names) == {"1-str", "1-re", "2-str", "2-re", "3-str", "3-re"}

    def test_filters(self) -> None:
        input_string = "One Two Three"

        matches = Matches()

        matches.extend(StringPattern("One", name="1-str", tags=["One", "str"]).matches(input_string))
        matches.extend(RePattern("One", name="1-re", tags=["One", "re"]).matches(input_string))
        matches.extend(StringPattern("Two", name="2-str", tags=["Two", "str"]).matches(input_string))
        matches.extend(RePattern("Two", name="2-re", tags=["Two", "re"]).matches(input_string))
        matches.extend(StringPattern("Three", name="3-str", tags=["Three", "str"]).matches(input_string))
        matches.extend(RePattern("Three", name="3-re", tags=["Three", "re"]).matches(input_string))

        selection = matches.starting(0)
        assert len(selection) == 2

        selection = matches.starting(0, lambda m: "str" in m.tags)
        assert len(selection) == 1
        assert selection[0].pattern.name == "1-str"

        selection = matches.ending(7, predicate=lambda m: "str" in m.tags)
        assert len(selection) == 1
        assert selection[0].pattern.name == "2-str"

        selection = matches.previous(matches.named("2-str")[0])
        assert len(selection) == 2
        assert selection[0].pattern.name == "1-str"
        assert selection[1].pattern.name == "1-re"

        anchor = matches.named("2-str")[0]

        selection = matches.previous(anchor, lambda m: "str" in m.tags)
        assert len(selection) == 1
        assert selection[0].pattern.name == "1-str"

        selection = matches.next(anchor)
        assert len(selection) == 2
        assert selection[0].pattern.name == "3-str"
        assert selection[1].pattern.name == "3-re"

        single = matches.next(anchor, index=0, predicate=lambda m: "re" in m.tags)
        assert single is not None
        assert single.pattern.name == "3-re"

        selection = matches.next(anchor, lambda m: "re" in m.tags)
        assert len(selection) == 1
        assert selection[0].pattern.name == "3-re"

        selection = matches.named("2-str", lambda m: "re" in m.tags)
        assert len(selection) == 0

        single = matches.named("2-re", lambda m: "re" in m.tags, 0)
        assert single is not None
        assert single.name == "2-re"

        selection = matches.named("2-re", lambda m: "re" in m.tags)
        assert len(selection) == 1
        assert selection[0].name == "2-re"

        single = matches.named("2-re", lambda m: "re" in m.tags, index=1000)
        assert single is None

    def test_raw(self) -> None:
        input_string = "0123456789"

        match = Match(0, 10, input_string=input_string, formatter=lambda s: s * 2)

        assert match.value == match.raw * 2  # type: ignore[operator]
        assert match.raw == input_string

        match.raw_end = 9
        match.raw_start = 1

        assert match.value == match.raw * 2
        assert match.raw == input_string[1:9]

        match.raw_end = None
        match.raw_start = None

        assert match.value == match.raw * 2
        assert match.raw == input_string

    def test_formatter_chain(self) -> None:
        input_string = "100"

        match = Match(0, 3, input_string=input_string, formatter=formatters(int, lambda s: s * 2, lambda s: s + 10))

        assert match.raw == input_string
        assert match.value == 100 * 2 + 10

    def test_to_dict(self) -> None:
        input_string = "One Two Two Three"

        matches = Matches()

        matches.extend(StringPattern("One", name="1", tags=["One", "str"]).matches(input_string))
        matches.extend(RePattern("One", name="1", tags=["One", "re"]).matches(input_string))
        matches.extend(StringPattern("Two", name="2", tags=["Two", "str"]).matches(input_string))
        matches.extend(RePattern("Two", name="2", tags=["Two", "re"]).matches(input_string))
        matches.extend(RePattern("Two", name="2", tags=["Two", "reBis"]).matches(input_string))
        matches.extend(StringPattern("Three", name="3", tags=["Three", "str"]).matches(input_string))
        matches.extend(RePattern("Three", name="3bis", tags=["Three", "re"]).matches(input_string))
        matches.extend(RePattern(r"(\w+)", name="words").matches(input_string))

        kvalues = matches.to_dict(first_value=True)
        assert kvalues == {"1": "One", "2": "Two", "3": "Three", "3bis": "Three", "words": "One"}
        assert kvalues.values_list["words"] == ["One", "Two", "Three"]

        kvalues = matches.to_dict(enforce_list=True)
        assert kvalues["words"] == ["One", "Two", "Three"]

        kvalues = matches.to_dict(details=True)
        assert kvalues["1"].value == "One"

        assert len(kvalues["2"]) == 2
        assert kvalues["2"][0].value == "Two"
        assert kvalues["2"][1].value == "Two"

        assert kvalues["3"].value == "Three"
        assert kvalues["3bis"].value == "Three"

        assert len(kvalues["words"]) == 4
        assert kvalues["words"][0].value == "One"
        assert kvalues["words"][1].value == "Two"
        assert kvalues["words"][2].value == "Two"
        assert kvalues["words"][3].value == "Three"

        kvalues = matches.to_dict(details=True)
        assert kvalues["1"].value == "One"

        assert len(kvalues.values_list["2"]) == 2
        assert kvalues.values_list["2"][0].value == "Two"
        assert kvalues.values_list["2"][1].value == "Two"

        assert kvalues["3"].value == "Three"
        assert kvalues["3bis"].value == "Three"

        assert len(kvalues.values_list["words"]) == 4
        assert kvalues.values_list["words"][0].value == "One"
        assert kvalues.values_list["words"][1].value == "Two"
        assert kvalues.values_list["words"][2].value == "Two"
        assert kvalues.values_list["words"][3].value == "Three"

    @pytest.mark.parametrize("enforce_list", [False, True])
    def test_to_dict_leaves_a_declared_list_unchanged(self, enforce_list: bool) -> None:
        declared = ["Ultimate", "Collector"]
        rebulk = Rebulk().string("UCE", name="edition", value=declared).string("Ext", name="edition", value="Extended")

        result = rebulk.matches("UCE Ext").to_dict(enforce_list=enforce_list)
        assert result == {"edition": ["Ultimate", "Collector", "Extended"]}
        assert declared == ["Ultimate", "Collector"]

        if not enforce_list:
            assert result.values_list["edition"] == [["Ultimate", "Collector"], "Extended"]

        assert rebulk.matches("UCE").to_dict(enforce_list=enforce_list) == {"edition": ["Ultimate", "Collector"]}

    @pytest.mark.parametrize("options", [{}, {"first_value": True}, {"enforce_list": True}])
    def test_to_dict_gives_its_own_lists(self, options: dict[str, bool]) -> None:
        declared = ["Ultimate", "Collector"]
        matches = Rebulk().string("UCE", name="edition", value=declared).matches("UCE")

        result = matches.to_dict(**options)
        result["edition"].append("changed")
        for value in result.values_list["edition"]:
            assert value == ["Ultimate", "Collector"]
            value.append("changed")

        assert declared == ["Ultimate", "Collector"]
        assert matches.to_dict(**options) == {"edition": ["Ultimate", "Collector"]}

    def test_to_dict_gives_its_own_list_after_a_scalar(self) -> None:
        declared = ["Ultimate", "Collector"]
        rebulk = Rebulk().string("Ext", name="edition", value="Extended").string("UCE", name="edition", value=declared)

        result = rebulk.matches("Ext UCE").to_dict()
        assert result == {"edition": ["Extended", ["Ultimate", "Collector"]]}

        result["edition"][1].append("changed")
        assert declared == ["Ultimate", "Collector"]
        assert result.values_list["edition"] == ["Extended", ["Ultimate", "Collector"]]

    @pytest.mark.parametrize("enforce_list", [False, True])
    @pytest.mark.parametrize("value", [["Ultimate", "Collector"], []])
    def test_to_dict_gives_a_repeated_list_once(self, value: list[str], enforce_list: bool) -> None:
        rebulk = Rebulk().string("UCE", name="edition", value=value).string("Ext", name="edition", value="Extended")

        assert rebulk.matches("UCE UCE").to_dict(enforce_list=enforce_list) == {"edition": value}
        assert rebulk.matches("UCE Ext UCE").to_dict(enforce_list=enforce_list) == {"edition": [*value, "Extended"]}
        assert rebulk.matches("Ext UCE UCE").to_dict(enforce_list=enforce_list) == {"edition": ["Extended", value]}

    @pytest.mark.parametrize("enforce_list", [False, True])
    def test_to_dict_keeps_a_different_list(self, enforce_list: bool) -> None:
        rebulk = Rebulk().string("UCE", name="edition", value=["Ultimate", "Collector"])
        rebulk.string("Dir", name="edition", value=["Director"])

        result = rebulk.matches("UCE Dir UCE Dir").to_dict(enforce_list=enforce_list)

        assert result == {"edition": ["Ultimate", "Collector", ["Director"]]}

    def test_chains(self) -> None:
        input_string = "wordX 10 20 30 40 wordA, wordB, wordC 70 80 wordX"

        matches = Matches(input_string=input_string)

        matches.extend(RePattern(r"\d+", name="digit").matches(input_string))
        matches.extend(RePattern("[a-zA-Z]+", name="word").matches(input_string))

        assert len(matches) == 11

        a_start = input_string.find("wordA")

        b_start = input_string.find("wordB")
        b_end = b_start + len("wordB")

        c_start = input_string.find("wordC")
        c_end = c_start + len("wordC")

        chain_before = matches.chain_before(b_start, " ,", predicate=lambda match: match.name == "word")
        assert len(chain_before) == 1
        assert chain_before[0].value == "wordA"

        chain_before = matches.chain_before(Match(b_start, b_start), " ,", predicate=lambda match: match.name == "word")
        assert len(chain_before) == 1
        assert chain_before[0].value == "wordA"

        chain_before = matches.chain_before(b_start, " ,", predicate=lambda match: match.name == "digit")
        assert len(chain_before) == 0

        chain_before = matches.chain_before(a_start, " ,", predicate=lambda match: match.name == "digit")
        assert len(chain_before) == 4
        assert [match.value for match in chain_before] == ["40", "30", "20", "10"]

        chain_after = matches.chain_after(b_end, " ,", predicate=lambda match: match.name == "word")
        assert len(chain_after) == 1
        assert chain_after[0].value == "wordC"

        chain_after = matches.chain_after(Match(b_end, b_end), " ,", predicate=lambda match: match.name == "word")
        assert len(chain_after) == 1
        assert chain_after[0].value == "wordC"

        chain_after = matches.chain_after(b_end, " ,", predicate=lambda match: match.name == "digit")
        assert len(chain_after) == 0

        chain_after = matches.chain_after(c_end, " ,", predicate=lambda match: match.name == "digit")
        assert len(chain_after) == 2
        assert [match.value for match in chain_after] == ["70", "80"]

        chain_after = matches.chain_after(c_end, " ,", end=10000, predicate=lambda match: match.name == "digit")
        assert len(chain_after) == 2
        assert [match.value for match in chain_after] == ["70", "80"]

    def test_chain_past_the_end_of_the_input_string(self) -> None:
        first, last = Match(0, 2), Match(8, 10)
        matches = Matches([first, last], "ab-")

        assert matches.chain_before(8, "-") == []
        assert matches.chain_before(10, "-") == [last]
        assert matches.chain_after(2, "-") == []
        assert matches.chain_after(0, "-") == [first]

    def test_holes(self) -> None:
        input_string = "1" * 10 + "2" * 10 + "3" * 10 + "4" * 10 + "5" * 10 + "6" * 10 + "7" * 10

        hole1 = Match(0, 10, input_string=input_string)
        hole2 = Match(20, 30, input_string=input_string)
        hole3 = Match(30, 40, input_string=input_string)
        hole4 = Match(60, 70, input_string=input_string)

        matches = Matches([hole1, hole2], input_string=input_string)
        matches.append(hole3)
        matches.append(hole4)

        holes = list(matches.holes())
        assert len(holes) == 2
        assert holes[0].span == (10, 20)
        assert holes[0].value == "2" * 10
        assert holes[1].span == (40, 60)
        assert holes[1].value == "5" * 10 + "6" * 10

        holes = list(matches.holes(5, 15))
        assert len(holes) == 1
        assert holes[0].span == (10, 15)
        assert holes[0].value == "2" * 5

        holes = list(matches.holes(5, 15, formatter=lambda value: "formatted"))
        assert len(holes) == 1
        assert holes[0].span == (10, 15)
        assert holes[0].value == "formatted"

        holes = list(matches.holes(5, 15, predicate=lambda hole: False))
        assert len(holes) == 0

    def test_holes_empty(self) -> None:
        input_string = "Test hole on empty matches"
        matches = Matches(input_string=input_string)
        holes = matches.holes()
        assert len(holes) == 1
        assert holes[0].value == input_string

    def test_holes_seps(self) -> None:
        input_string = "Test hole - with many separators + included"
        match = StringPattern("many").matches(input_string)

        matches = Matches(match, input_string)
        holes = matches.holes()

        assert len(holes) == 2

        holes = matches.holes(seps="-+")

        assert len(holes) == 4
        assert [hole.value for hole in holes] == ["Test hole ", " with ", " separators ", " included"]

    @pytest.mark.parametrize(
        ("input_string", "expected"),
        [("a--b", ["a", "-b"]), ("a---b", ["a", "-", "b"]), ("-a", ["-a"]), ("a-", ["a"])],
    )
    def test_holes_beginning_with_a_separator(self, input_string: str, expected: list[str]) -> None:
        assert [hole.value for hole in Matches(input_string=input_string).holes(seps="-")] == expected

    def test_holes_separator_after_a_match(self) -> None:
        matches = Matches([Match(5, 9)], "a--b x264-c")

        assert [hole.value for hole in matches.holes(seps="-")] == ["a", "-b ", "-c"]

    @pytest.mark.parametrize("position", [2, 3])
    def test_holes_empty_match_on_the_last_character(self, position: int) -> None:
        matches = Matches([Match(0, 2), Match(position, position)], "abc")

        assert [hole.span for hole in matches.holes()] == [(2, 3)]
        assert [hole.span for hole in matches.holes(1, 3)] == [(2, 3)]

    def test_holes_seps_of_an_empty_input_string(self) -> None:
        assert Matches(input_string="").holes(seps="-") == []

    def test_holes_seps_without_an_input_string(self) -> None:
        with pytest.raises(AssertionError, match="input_string must be defined"):
            Matches([Match(0, 2)]).holes(seps="-")

    def test_holes_seps_past_the_end_of_the_input_string(self) -> None:
        matches = Matches([Match(0, 2), Match(8, 10)], "abc")

        assert [hole.span for hole in matches.holes(seps="-")] == [(2, 8)]
        assert matches.holes(seps="-") == matches.holes()

    def test_holes_from_a_match(self) -> None:
        input_string = "ab cd ef"
        matches = Matches([Match(6, 8, input_string=input_string)], input_string)

        assert not matches.holes(6)
        assert not matches.holes(6, seps=" ")
        assert [hole.span for hole in matches.holes(4, seps=" ")] == [(4, 5)]

    def test_holes_of_a_slice(self) -> None:
        input_string = "ab cd ef"
        matches = Matches([Match(0, 2), Match(3, 5)], input_string)

        assert [hole.value for hole in matches[1:].holes()] == ["ab ", " ef"]
        assert [hole.value for hole in matches[1:].holes(seps=" ")] == ["ab", " ef"]


class TestNamedMultiple:
    @staticmethod
    def _matches() -> Matches:
        input_string = "a b c d"
        return Matches(
            [
                Match(0, 1, name="title", input_string=input_string),
                Match(2, 3, name="episode_title", input_string=input_string),
                Match(4, 5, name="title", input_string=input_string),
                Match(6, 7, name="year", input_string=input_string),
            ]
        )

    def test_any_of_several_names(self) -> None:
        matches = self._matches()
        selection = matches.named("title", "episode_title")
        assert [(m.name, m.start) for m in selection] == [("title", 0), ("title", 4), ("episode_title", 2)]

    def test_single_name_unchanged(self) -> None:
        matches = self._matches()
        assert [m.start for m in matches.named("title")] == [0, 4]

    def test_index_with_multiple_names(self) -> None:
        matches = self._matches()
        first = matches.named("episode_title", "year", index=0)
        assert first is not None
        assert first.name == "episode_title"

    def test_predicate_with_multiple_names(self) -> None:
        matches = self._matches()
        selection = matches.named("title", "year", predicate=lambda m: m.start > 3)
        assert [m.start for m in selection] == [4, 6]

    def test_duplicate_names_deduplicated(self) -> None:
        matches = self._matches()
        assert [m.start for m in matches.named("title", "title")] == [0, 4]

    def test_missing_names(self) -> None:
        matches = self._matches()
        assert matches.named("nope", "nada") == []

    def test_unexpected_keyword_rejected(self) -> None:
        matches = self._matches()
        with pytest.raises(TypeError, match="unexpected keyword"):
            matches.named("title", indx=0)  # type: ignore[call-overload]


if TYPE_CHECKING:

    def _named_reveal_types(matches: Matches) -> None:
        assert_type(matches.named("title", "episode_title"), "list[Match]")
        assert_type(matches.named("title", "episode_title", index=0), "Match | None")
        assert_type(matches.named("title", index=0), "Match | None")
        assert_type(matches.named("title", 0), "Match | None")
        assert_type(matches.named("title", lambda m: True), "list[Match]")

    def _to_dict_reveal_types(matches: Matches) -> None:
        # enforce_list=True -> every value is a list (predictable, typable)
        assert_type(matches.to_dict(enforce_list=True)["x"], list[Any])


class _Counted:
    """
    Value that counts the comparisons with it.
    """

    compared = 0

    def __init__(self, value: int) -> None:
        self.value = value

    def __eq__(self, other: object) -> bool:
        _Counted.compared += 1
        return isinstance(other, _Counted) and self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)


@pytest.mark.parametrize("options", [{}, {"enforce_list": True}, {"first_value": True}])
def test_to_dict_compares_values_in_proportion_to_their_number(
    monkeypatch: pytest.MonkeyPatch, options: dict[str, bool]
) -> None:
    monkeypatch.setattr("rebulk.utils._HASHED_LIKE_EQUAL", {_Counted})
    for length in (100, 200):
        # Each value is there twice, so that some are compared.
        matches = Matches([Match(i, i + 1, name="n", value=_Counted(i // 2)) for i in range(length)])
        _Counted.compared = 0

        values = matches.to_dict(**options)

        assert _Counted.compared <= 3 * length
        if "first_value" not in options:
            assert len(values["n"]) == length / 2


@pytest.mark.parametrize(
    ("values", "expected", "listed"),
    [
        ([1, 1.0, "a", True, "a"], [1, "a"], [1, "a"]),
        ([{1}, frozenset({1}), {2}], [{1}, {2}], [{1}, {2}]),
        ([frozenset({1}), {1}, {2}], [frozenset({1}), {2}], [frozenset({1}), {2}]),
        # The items of a first list value are the values already there.
        ([["a", "b"], "b", ["a", "b"], "c"], ["a", "b", "c"], [["a", "b"], "b", "c"]),
        (["a", ["a"], ["a"], "b", "a"], ["a", ["a"], "b"], ["a", ["a"], "b"]),
    ],
)
def test_to_dict_keeps_once_equal_values(values: list[Any], expected: list[Any], listed: list[Any]) -> None:
    matches = Matches([Match(i, i + 1, name="n", value=value) for i, value in enumerate(values)])

    converted = matches.to_dict()

    assert repr(converted["n"]) == repr(expected)
    assert repr(converted.values_list["n"]) == repr(listed)


def test_to_dict_keeps_a_value_that_differs_from_itself() -> None:
    nan = float("nan")
    matches = Matches([Match(i, i + 1, name="n", value=nan) for i in range(3)])

    converted = matches.to_dict()

    assert len(converted["n"]) == 2
    assert len(converted.values_list["n"]) == 1


class _Size:
    """
    Value whose hash differs from the one of an equal value, as the quantities of guessit.
    """

    def __init__(self, text: str) -> None:
        self.text = text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Size) and float(self.text) == float(other.text)

    def __hash__(self) -> int:
        return hash(self.text)


@pytest.mark.parametrize("wrap", [lambda size: size, lambda size: (size,)])
def test_equal_values_with_other_hashes_are_equal(wrap: Callable[[_Size], Any]) -> None:
    one, two, equal = _Size("1"), _Size("2"), _Size("1.0")
    values = [wrap(size) for size in (one, two, equal)]

    converted = Matches([Match(i, i + 1, name="n", value=value) for i, value in enumerate(values)]).to_dict()
    assert converted["n"] == values[:2]
    assert len(converted.values_list["n"]) == 2

    same_span = Matches([Match(0, 5, value=value) for value in values])
    assert len(same_span.conflicting(Match(0, 9))) == 2
    assert len(same_span.at_span((0, 5))) == 3
    assert len(same_span.chain_before(5, "")) == 2
    assert len(same_span.chain_after(0, "")) == 2

    parents = Matches([Match(0, 5, parent=Match(0, 9, value=value)) for value in values])
    assert len(parents.conflicting(Match(0, 9))) == 2


def test_consequences_find_an_equal_value_with_another_hash() -> None:
    held = [Match(0, 5, value=_Size("2")), Match(0, 5, value=_Size("1"))]
    given = Match(0, 5, value=_Size("1.0"))

    assert AppendMatch().then(Matches(held), [given], None) == []
    assert RemoveMatch().then(Matches(held), [given], None) == [held[1]]


@pytest.mark.parametrize("one_span", [False, True])
def test_to_dict_with_details_compares_matches_in_proportion_to_their_number(
    monkeypatch: pytest.MonkeyPatch, one_span: bool
) -> None:
    compared = 0
    equal_matches = Match.__eq__

    def counting_equal(self: Match, other: object) -> bool:
        nonlocal compared
        compared += 1
        return equal_matches(self, other)

    monkeypatch.setattr(Match, "__eq__", counting_equal)
    for length in (100, 200):
        matches = Matches([Match(0 if one_span else i, 200, name="n", value=i // 2) for i in range(length)])
        compared = 0

        converted = matches.to_dict(details=True)

        assert compared <= 3 * length
        assert len(converted["n"]) == (length / 2 if one_span else length)
