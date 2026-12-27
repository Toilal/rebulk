#!/usr/bin/env python
from __future__ import annotations

from typing import Any

import pytest

from rebulk.test.default_rules_module import (
    RuleAppend0,
    RuleAppend1,
    RuleAppend2,
    RuleAppend3,
    RuleAppendTags0,
    RuleAppendTags1,
    RuleRemove0,
    RuleRemove1,
    RuleRemoveTags0,
    RuleRemoveTags1,
    RuleRename0,
    RuleRename1,
    RuleRename2,
    RuleRename3,
)

from ..match import Match, Matches
from ..rebulk import Rebulk
from ..rules import AppendMatch, AppendTags, Consequence, RemoveMatch, RemoveTags, RenameMatch, Rule, Rules
from . import rules_module as rm
from .rules_module import Rule0, Rule1, Rule1Disabled, Rule2, Rule3


def test_rule_priority() -> None:
    matches = Matches([Match(1, 2)])

    rules = Rules(Rule1, Rule2())

    rules.execute_all_rules(matches, {})
    assert len(matches) == 0
    matches = Matches([Match(1, 2)])

    rules = Rules(Rule1(), Rule0)

    rules.execute_all_rules(matches, {})
    assert len(matches) == 1
    assert matches[0] == Match(3, 4)


def test_rules_duplicates() -> None:
    rules = Rules(Rule1, Rule1)

    assert len(rules) == 1


class ParameterizedRule(Rule):
    def __init__(self, value: int) -> None:
        super().__init__()
        self.value = value

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return True

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        matches.append(Match(self.value, self.value + 1))


class DependsOnParameterizedRule(Rule):
    dependency = ParameterizedRule

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return len(matches) == 2

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        matches.clear()


def test_rules_distinct_instances_of_same_class() -> None:
    first, second = ParameterizedRule(1), ParameterizedRule(3)
    rules = Rules(first, second)

    assert rules == [first, second]
    assert first != second

    matches = Matches()
    rules.execute_all_rules(matches, {})

    assert [match.span for match in matches] == [(1, 2), (3, 4)]


def test_rules_same_instance_deduplicated() -> None:
    rule = ParameterizedRule(1)

    assert len(Rules(rule, rule)) == 1


def test_rules_instance_not_equal_to_class_registered_rule() -> None:
    rules = Rules(Rule1, Rule1())

    assert len(rules) == 2


def test_rules_dependency_on_class_with_several_instances() -> None:
    rules = Rules(DependsOnParameterizedRule, ParameterizedRule(1), ParameterizedRule(3))

    matches = Matches()
    rules.execute_all_rules(matches, {})

    assert len(matches) == 0


def test_rule_disabled() -> None:
    matches = Matches([Match(1, 2)])

    rules = Rules(Rule1Disabled(), Rule2())

    rules.execute_all_rules(matches, {})
    assert len(matches) == 2
    assert matches[0] == Match(1, 2)
    assert matches[1] == Match(3, 4)


def test_rule_when() -> None:
    matches = Matches([Match(1, 2)])

    rules = Rules(Rule3())

    rules.execute_all_rules(matches, {"when": False})
    assert len(matches) == 1
    assert matches[0] == Match(1, 2)

    matches = Matches([Match(1, 2)])

    rules.execute_all_rules(matches, {"when": True})
    assert len(matches) == 2
    assert matches[0] == Match(1, 2)
    assert matches[1] == Match(3, 4)


class TestDefaultRules:
    def test_remove(self) -> None:
        rules = Rules(RuleRemove0)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 0

        rules = Rules(RuleRemove1)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 0

    def test_append(self) -> None:
        rules = Rules(RuleAppend0)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 2

        rules = Rules(RuleAppend1)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 2

        rules = Rules(RuleAppend2)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 2
        assert len(matches.named("renamed")) == 1

        rules = Rules(RuleAppend3)

        matches = Matches([Match(1, 2)])
        rules.execute_all_rules(matches, {})

        assert len(matches) == 2
        assert len(matches.named("renamed")) == 1

    def test_rename(self) -> None:
        rules = Rules(RuleRename0)

        matches = Matches([Match(1, 2, name="original")])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("original")) == 1
        assert len(matches.named("renamed")) == 0

        rules = Rules(RuleRename1)

        matches = Matches([Match(5, 10, name="original")])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("original")) == 0
        assert len(matches.named("renamed")) == 1

        rules = Rules(RuleRename2)

        matches = Matches([Match(5, 10, name="original")])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("original")) == 0
        assert len(matches.named("renamed")) == 1

        rules = Rules(RuleRename3)

        matches = Matches([Match(5, 10, name="original")])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("original")) == 0
        assert len(matches.named("renamed")) == 1

    def test_append_tags(self) -> None:
        rules = Rules(RuleAppendTags0)

        matches = Matches([Match(1, 2, name="tags", tags=["other"])])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("tags")) == 1
        assert matches.named("tags")[0].tags == ["other", "new-tag"]

        rules = Rules(RuleAppendTags1)

        matches = Matches([Match(1, 2, name="tags", tags=["other"])])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("tags")) == 1
        assert matches.named("tags")[0].tags == ["other", "new-tag"]

    def test_append_tags_keeps_sibling_matches_indexed(self) -> None:
        class TagFirstWord(Rule):
            consequence = AppendTags(["first"])

            def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
                return matches.tagged("word", lambda match: match.value == "a", index=0)

        tags = ["word"]
        rebulk = Rebulk().string("a", "b", "c", tags=tags).rules(TagFirstWord)
        matches = rebulk.matches("a b c")

        first = matches.tagged("first")
        assert [match.value for match in first] == ["a"]
        assert {match.value: match.tags for match in matches} == {"a": ["word", "first"], "b": ["word"], "c": ["word"]}
        assert tags == ["word"]

        for match in list(matches):
            matches.remove(match)
        assert not matches.tagged("word")
        assert not matches.tagged("first")

    def test_remove_tags(self) -> None:
        rules = Rules(RuleRemoveTags0)

        matches = Matches([Match(1, 2, name="tags", tags=["other", "new-tag"])])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("tags")) == 1
        assert matches.named("tags")[0].tags == ["other"]

        rules = Rules(RuleRemoveTags1)

        matches = Matches([Match(1, 2, name="tags", tags=["other", "new-tag"])])
        rules.execute_all_rules(matches, {})

        assert len(matches.named("tags")) == 1
        assert matches.named("tags")[0].tags == ["other"]

    @pytest.mark.parametrize("alone", [True, False])
    def test_append_tags_already_there(self, alone: bool) -> None:
        match = Match(0, 2, tags=["b", "twice", "twice"])
        matches = Matches([match])
        AppendTags(["new", "b", "a", "new", "twice"]).then(matches, match if alone else [match], None)

        assert match.tags == ["b", "twice", "twice", "new", "a"]
        assert len(matches.tagged("b")) == 1
        assert len(matches.tagged("new")) == 1

    @pytest.mark.parametrize("alone", [True, False])
    def test_remove_tags_held_twice(self, alone: bool) -> None:
        match = Match(0, 2, tags=["twice", "other", "twice"])
        matches = Matches([match])
        RemoveTags(["twice", "missing"]).then(matches, match if alone else [match], None)

        assert match.tags == ["other"]
        assert not matches.tagged("twice")
        assert len(matches.tagged("other")) == 1

    @pytest.mark.parametrize("alone", [True, False])
    @pytest.mark.parametrize(
        ("consequence", "name", "tags"),
        [
            (AppendTags(["new"]), "empty", ["old", "new"]),
            (RemoveTags(["old"]), "empty", []),
            (RenameMatch("renamed"), "renamed", ["old"]),
        ],
    )
    def test_change_an_empty_match(self, consequence: Consequence, name: str, tags: list[str], alone: bool) -> None:
        match = Match(3, 3, name="empty", tags=["old"])
        matches = Matches([match])
        consequence.then(matches, match if alone else [match], None)

        assert len(matches) == 1
        assert matches.named(name, index=0) is match
        assert match.tags == tags
        assert all(matches.tagged(tag, index=0) is match for tag in tags)

    @pytest.mark.parametrize("consequence", [AppendTags(["new"]), RemoveTags(["old"]), RenameMatch("renamed")])
    def test_change_a_match_not_in_the_sequence(self, consequence: Consequence) -> None:
        match = Match(3, 3, name="empty", tags=["old"])
        matches = Matches([Match(0, 2)])
        consequence.then(matches, match, None)

        assert [held.span for held in matches] == [(0, 2)]
        assert (match.name, match.tags) == ("empty", ["old"])


class TestEqualMatches:
    """
    Consequences applied to one of two matches that only differ by their tags.
    """

    @staticmethod
    def _apply(consequence: Consequence, *indexes: int) -> tuple[list[Match], Matches]:
        equal = [Match(0, 2, name="equal", tags=["a"]), Match(0, 2, name="equal", tags=["b"])]
        matches = Matches(equal)
        consequence.then(matches, [equal[index] for index in indexes], None)
        return equal, matches

    @pytest.mark.parametrize("indexes", [(1,), (1, 1)])
    def test_remove(self, indexes: tuple[int, ...]) -> None:
        equal, matches = self._apply(RemoveMatch(), *indexes)

        assert len(matches) == 1
        assert matches[0] is equal[0]

    def test_remove_from_a_rule(self) -> None:
        class RemoveB(Rule):
            consequence = RemoveMatch

            def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
                return matches.tagged("b", index=0)

        rebulk = Rebulk().string("ab", tags=["a"]).string("ab", tags=["b"]).rules(RemoveB)

        assert [match.tags for match in rebulk.matches("ab")] == [["a"]]

    def test_remove_a_match_held_twice(self) -> None:
        held, equal = Match(0, 2, private=True), Match(0, 2)
        matches = Matches([equal, held, held])
        RemoveMatch().then(matches, [held, held, held], None)

        assert len(matches) == 1
        assert matches[0] is equal

    def test_remove_a_match_not_in_the_sequence(self) -> None:
        matches = Matches([Match(0, 2, tags=["a"]), Match(3, 4)])
        RemoveMatch().then(matches, [Match(0, 2, tags=["b"])], None)

        assert [match.span for match in matches] == [(3, 4)]

    @pytest.mark.parametrize("indexes", [(1,), (1, 1)])
    def test_append_tags(self, indexes: tuple[int, ...]) -> None:
        equal, matches = self._apply(AppendTags(["new"]), *indexes)

        assert len(matches) == 2
        assert equal[0].tags == ["a"]
        assert equal[1].tags == ["b", "new"]
        assert matches.tagged("new", index=0) is equal[1]

    def test_append_tags_to_both(self) -> None:
        equal, matches = self._apply(AppendTags(["new"]), 0, 1)

        assert len(matches) == 2
        assert [match.tags for match in equal] == [["a", "new"], ["b", "new"]]

    def test_append_tags_to_a_single_match(self) -> None:
        equal = [Match(0, 2, tags=["a"]), Match(0, 2, tags=["b"])]
        matches = Matches(equal)
        AppendTags(["new"]).then(matches, equal[1], None)

        assert [match.tags for match in matches] == [["a"], ["b", "new"]]

    def test_remove_tags(self) -> None:
        equal, matches = self._apply(RemoveTags(["a", "b"]), 1)

        assert len(matches) == 2
        assert [match.tags for match in equal] == [["a"], []]

    def test_remove_tags_from_a_single_match(self) -> None:
        equal = [Match(0, 2, tags=["a"]), Match(0, 2, tags=["b"])]
        matches = Matches(equal)
        RemoveTags(["a", "b"]).then(matches, equal[1], None)

        assert [match.tags for match in matches] == [["a"], []]

    def test_rename(self) -> None:
        equal, matches = self._apply(RenameMatch("renamed"), 1)

        assert len(matches) == 2
        assert matches.named("equal", index=0) is equal[0]
        assert matches.named("renamed", index=0) is equal[1]

    def test_rename_both(self) -> None:
        equal, matches = self._apply(RenameMatch("renamed"), 0, 1)

        assert len(matches) == 1
        assert matches[0] is equal[0]

    @pytest.mark.parametrize("alone", [True, False])
    @pytest.mark.parametrize(
        ("consequence", "name", "tags"),
        [
            (AppendTags(["new"]), "equal", ["old", "other", "new"]),
            (RemoveTags(["old"]), "equal", ["other"]),
            (RenameMatch("renamed"), "renamed", ["old", "other"]),
        ],
    )
    def test_change_the_held_match_equal_to_a_copy(
        self, consequence: Consequence, name: str, tags: list[str], alone: bool
    ) -> None:
        held = Match(0, 2, name="equal", tags=["old", "other"], private=True)
        copy = Match(0, 2, name="equal", tags=["copy"])
        matches = Matches([held])
        consequence.then(matches, copy if alone else [copy, copy], None)

        assert len(matches) == 1
        assert matches.named(name, index=0) is held
        assert held.tags == tags
        assert (copy.name, copy.tags) == (name, ["copy"])

    @pytest.mark.parametrize("alone", [True, False])
    @pytest.mark.parametrize(
        ("consequence", "expected"),
        [
            (AppendTags(["new"]), [("renamed", ["old", "new"])]),
            (RemoveTags(["old"]), [("renamed", [])]),
            (RemoveMatch(), []),
            (RenameMatch("again"), [("again", ["old"])]),
        ],
    )
    def test_consequence_after_the_rename_of_a_copy(
        self, consequence: Consequence, expected: list[tuple[str, list[str]]], alone: bool
    ) -> None:
        class RenameFirst(Rule):
            def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
                copy = Match(0, 2, name="equal")
                return (copy, copy) if alone else ([copy], [copy])

        RenameFirst.consequence = [RenameMatch("renamed"), consequence]
        matches = Matches([Match(0, 2, name="equal", tags=["old"])])
        Rules(RenameFirst).execute_all_rules(matches, {})

        assert [(match.name, match.tags) for match in matches] == expected


def test_rule_module() -> None:
    rules = Rules(rm)

    matches = Matches([Match(1, 2)])
    rules.execute_all_rules(matches, {})

    assert len(matches) == 1


def test_rule_repr() -> None:
    assert str(Rule0()) == "<Rule0>"
    assert str(Rule1()) == "<Rule1>"
    assert str(Rule2()) == "<Rule2>"
    assert str(Rule1Disabled()) == "<Disabled Rule1>"


class DependsOnUnregisteredRule1Instance(Rule):
    dependency = Rule1()

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return False


def test_rules_dependency_on_unregistered_instance_resolves_to_class() -> None:
    rules = Rules(Rule1, DependsOnUnregisteredRule1Instance)

    rules.execute_all_rules(Matches(), {})


def _count_comparisons(monkeypatch: pytest.MonkeyPatch, consequence: Consequence, length: int, step: int) -> int:
    compared = 0
    equal = Match.__eq__

    def counting_equal(self: Match, other: object) -> bool:
        nonlocal compared
        compared += 1
        return equal(self, other)

    def match(position: int, name: str) -> Match:
        return Match(position, position + 1, name=name, value=position)

    matches = Matches([match(position, "held") for position in range(length)])
    if isinstance(consequence, AppendMatch):
        given = [match(position, "added") for position in range(0, length, step)]
    else:
        # Equal copies and held matches are both looked up.
        given = [match(position, "held") if position % 3 else matches[position] for position in range(0, length, step)]
    with monkeypatch.context() as patch:
        patch.setattr(Match, "__eq__", counting_equal)
        consequence.then(matches, given, None)

    changed = [match for match in matches if match.name != "held" or match.tags]
    if isinstance(consequence, RemoveMatch):
        assert len(matches) == length - len(given)
    else:
        assert len(changed) == len(given)
    return compared


@pytest.mark.parametrize("step", [1, 2])
@pytest.mark.parametrize(
    "consequence",
    [AppendMatch(), RemoveMatch(), RenameMatch("renamed"), AppendTags(["tag"])],
    ids=lambda c: type(c).__name__,
)
def test_consequences_compare_matches_in_proportion_to_their_number(
    monkeypatch: pytest.MonkeyPatch, consequence: Consequence, step: int
) -> None:
    comparisons = _count_comparisons(monkeypatch, consequence, 100, step)

    assert 0 < comparisons <= 4 * 100
    assert _count_comparisons(monkeypatch, consequence, 200, step) <= 2 * comparisons + 4


def test_consequences_look_for_a_match_moved_after_a_lookup() -> None:
    moved = Match(0, 1, value="a")
    matches = Matches([moved, Match(4, 5, value="b")])
    assert matches.starting(0) == [moved]
    moved.start, moved.end = 2, 3

    assert AppendMatch().then(matches, [Match(2, 3, value="a")], None) == []
    assert RemoveMatch().then(matches, [Match(0, 1, value="a")], None) == []
    assert RemoveMatch().then(matches, [Match(2, 3, value="a")], None) == [moved]
    assert [match.value for match in matches] == ["b"]


def test_append_match_adds_once_matches_equal_to_each_other() -> None:
    first, second = Match(0, 1, value="a"), Match(0, 1, value="a")
    matches = Matches()

    (appended,) = AppendMatch().then(matches, [first, second, first], None)

    assert appended is first
    assert len(matches) == 1


def test_append_match_compares_with_the_name_of_the_matches_it_renamed() -> None:
    matches = Matches()

    appended = AppendMatch("name").then(matches, [Match(0, 1, value="a"), Match(0, 1, value="a", name="name")], None)

    assert len(appended) == len(matches) == 1


def test_remove_match_takes_as_many_equal_matches_as_given_in_their_order() -> None:
    held = [Match(0, 1, value="a") for _ in range(3)]
    matches = Matches(held)

    removed = RemoveMatch().then(matches, [Match(0, 1, value="a"), held[2], None], None)

    assert [id(match) for match in removed] == [id(held[0]), id(held[2])]
    assert [id(match) for match in matches] == [id(held[1])]


def test_remove_match_takes_a_match_held_twice_as_many_times_as_given() -> None:
    match, other = Match(0, 1, value="a"), Match(2, 3, value="b")
    matches = Matches([match, other, match, match])

    assert len(RemoveMatch().then(matches, [match, match], None)) == 2
    assert [held.value for held in matches] == ["b", "a"]


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("equal", [False, True])
@pytest.mark.parametrize(
    "consequence", [AppendMatch(), RemoveMatch(), RenameMatch("renamed")], ids=lambda c: type(c).__name__
)
def test_consequences_compare_matches_of_one_span_in_proportion_to_their_number(
    monkeypatch: pytest.MonkeyPatch, consequence: Consequence, equal: bool, order: int
) -> None:
    compared = 0
    equal_matches = Match.__eq__

    def counting_equal(self: Match, other: object) -> bool:
        nonlocal compared
        compared += 1
        return equal_matches(self, other)

    monkeypatch.setattr(Match, "__eq__", counting_equal)
    for length in (100, 200):
        held = [Match(0, 5, value=0 if equal else i) for i in range(length)]
        copies = [Match(0, 5, value=0 if equal else i) for i in range(length)][::order]
        matches = Matches(held)
        compared = 0

        consequence.then(matches, [*copies, *held], None)

        assert compared <= 8 * length


def test_consequences_find_the_first_match_of_the_sequence_whose_value_is_equal() -> None:
    held = [Match(0, 5, value=value) for value in ({2}, frozenset({1}), {1}, frozenset({1}))]

    for given in ({1}, frozenset({1})):
        matches = Matches(held)
        removed = RemoveMatch().then(matches, [Match(0, 5, value=given) for _ in range(4)], None)
        assert [id(match) for match in removed] == [id(match) for match in held[1:]]
        assert [id(match) for match in matches] == [id(held[0])]


def test_append_match_finds_an_equal_match_whose_parent_it_renames() -> None:
    parent = Match(0, 5, value="p")
    child = Match(1, 3, name="named", value="c", parent=parent)
    matches = Matches([child])
    copy = Match(1, 3, name="named", value="c", parent=parent)

    assert AppendMatch("named").then(matches, [parent, copy], None) == [parent]
