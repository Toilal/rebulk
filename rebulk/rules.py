#!/usr/bin/env python
"""
Abstract rule class definition and rule engine implementation
"""

from __future__ import annotations

import inspect
from abc import ABCMeta, abstractmethod
from collections import defaultdict
from itertools import groupby
from logging import getLogger
from typing import TYPE_CHECKING, Any, ClassVar, cast

from . import debug
from .match import Match
from .toposort import toposort
from .utils import hash_or_none, is_iterable

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

    from .match import Matches

log = getLogger(__name__).log


class Consequence(metaclass=ABCMeta):
    """
    Definition of a consequence to apply.
    """

    @abstractmethod
    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:  # pragma: no cover
        """
        Action implementation.

        :param matches:
        :type matches: rebulk.match.Matches
        :param context:
        :type context:
        :param when_response: return object from when call.
        :type when_response: object
        :return: True if the action was runned, False if it wasn't.
        :rtype: bool
        """


class Condition(metaclass=ABCMeta):
    """
    Definition of a condition to check.
    """

    @abstractmethod
    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:  # pragma: no cover
        """
        Condition implementation.

        :param matches:
        :type matches: rebulk.match.Matches
        :param context:
        :type context:
        :return: truthy if rule should be triggered and execute then action, falsy if it should not.
        :rtype: object
        """


class CustomRule(Condition, Consequence, metaclass=ABCMeta):
    """
    Definition of a rule to apply
    """

    priority: ClassVar[int] = 0
    name: ClassVar[str | None] = None
    dependency: ClassVar[Any] = None
    properties: ClassVar[dict[str, Any]] = {}

    _class_registered: bool = False

    def __init__(self, log_level: int | None = None) -> None:
        self.defined_at = debug.defined_at()
        self.log_level: int
        if log_level is None and not hasattr(self, "log_level"):
            self.log_level = debug.LOG_LEVEL

    def enabled(self, context: dict[str, Any] | None) -> bool:
        """
        Disable rule.

        :param context:
        :type context:
        :return: True if rule is enabled, False if disabled
        :rtype: bool
        """
        return True

    def __lt__(self, other: CustomRule) -> bool:
        return self.priority > other.priority

    def __repr__(self) -> str:
        defined = ""
        if self.defined_at:
            defined = f"@{self.defined_at}"
        return f"<{self.name if self.name else self.__class__.__name__}{defined}>"

    def __eq__(self, other: object) -> bool:
        """
        Rules instantiated by rebulk from a class are equal to any other such instance of the same class,
        so that a rule class shared by several rebulks runs once. Rules given as instances are compared by
        identity, so that differently parameterized instances of a class are all kept.
        """
        if self is other:
            return True
        if not isinstance(other, CustomRule):
            return NotImplemented
        return self._class_registered and other._class_registered and self.__class__ is other.__class__

    def __hash__(self) -> int:
        return hash(self.__class__)


class Rule(CustomRule):
    """
    Definition of a rule to apply
    """

    consequence: ClassVar[Any] = None

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        assert self.consequence
        if is_iterable(self.consequence):
            if not is_iterable(when_response):
                when_response = [when_response]
            iterator = iter(when_response)
            for cons in self.consequence:
                if inspect.isclass(cons):
                    cons = cons()
                cons.then(matches, next(iterator), context)
        else:
            cons = self.consequence
            if inspect.isclass(cons):
                cons = cons()
            cons.then(matches, when_response, context)


class _HeldMatches:
    """
    Matches of a sequence with their index, to look one up comparing it only with those that may be equal to it.
    """

    def __init__(self, matches: Matches) -> None:
        self._by_id: defaultdict[int, dict[int, Match]] = defaultdict(dict)
        # By span, matches not hashed yet, and the others by hash of their name and value, None when they have none.
        self._groups: dict[Any, tuple[dict[int, Match], defaultdict[int | None, dict[int, Match]]]] = {}
        # Dict that holds each match in its group.
        self._holders: dict[int, dict[int, Match]] = {}
        for index, match in enumerate(matches):
            self.add(index, match)

    @staticmethod
    def _key(match: Match) -> tuple[Any, ...]:
        # Without the name of the parent, which may be renamed by the consequence while its child is held.
        return match.span, match.parent.span if match.parent is not None else None

    @staticmethod
    def _hash(match: Match) -> int | None:
        return hash_or_none((match.name, match.value))

    def add(self, index: int, match: Match) -> None:
        self._by_id[id(match)][index] = match
        unhashed, _ = self._groups.setdefault(self._key(match), ({}, defaultdict(dict)))
        unhashed[index] = match
        self._holders[index] = unhashed

    def find(self, match: Any) -> tuple[int, Match] | None:
        """
        Index of the match itself when it is held, else of the first match equal to it, with the match found.
        """
        if not isinstance(match, Match):
            return None
        itself = self._by_id.get(id(match))
        if itself:
            return next(iter(itself.items()))
        group = self._groups.get(self._key(match))
        if group is None:
            return None
        unhashed, by_hash = group
        if len(unhashed) == 1 and not by_hash:
            ((index, held),) = unhashed.items()
            return (index, held) if held == match else None
        for index, held in unhashed.items():
            self._holders[index] = by_hash[self._hash(held)]
            self._holders[index][index] = held
        unhashed.clear()
        match_hash = self._hash(match)
        candidates = by_hash.values() if match_hash is None else [by_hash.get(match_hash, {}), by_hash.get(None, {})]
        firsts = (next(((index, held) for index, held in some.items() if held == match), None) for some in candidates)
        return min((first for first in firsts if first), key=lambda first: first[0], default=None)

    def discard(self, index: int, match: Match) -> None:
        del self._by_id[id(match)][index]
        del self._holders.pop(index)[index]


class RemoveMatch(Consequence):
    """
    Remove matches returned by then, and return the ones that were held in the sequence
    """

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        if is_iterable(when_response):
            return self._remove(matches, list(when_response))
        removed = self._remove(matches, [when_response])
        return removed[0] if removed else None

    @staticmethod
    def _remove(matches: Matches, given: list[Match]) -> list[Match]:
        held_matches = _HeldMatches(matches)
        removed: dict[int, Match] = {}
        taken = set()
        for match in given:
            found = held_matches.find(match)
            if found is None:
                continue
            index, held = found
            if id(match) in taken and held is not match:
                continue
            taken.add(id(match))
            held_matches.discard(index, held)
            removed[index] = held
        for index in sorted(removed, reverse=True):
            del matches[index]
        return list(removed.values())


class AppendMatch(Consequence):
    """
    Append matches returned by then
    """

    def __init__(self, match_name: str | None = None) -> None:
        self.match_name = match_name

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        if is_iterable(when_response):
            ret = []
            when_response = list(when_response)
            held_matches = _HeldMatches(matches)
            for match in when_response:
                if held_matches.find(match) is None:
                    if self.match_name:
                        match.name = self.match_name
                    held_matches.add(len(matches), match)
                    matches.append(match)
                    ret.append(match)
            return ret
        if self.match_name:
            when_response.name = self.match_name
        if when_response not in matches:
            matches.append(when_response)
            return when_response
        return None


class RenameMatch(Consequence):
    """
    Rename matches returned by then
    """

    def __init__(self, match_name: str) -> None:
        self.match_name = match_name
        self.remove = RemoveMatch()
        self.append = AppendMatch()

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        given = list(when_response) if is_iterable(when_response) else [when_response]
        held_matches = _HeldMatches(matches)
        found = [match for match in given if held_matches.find(match) is not None]
        removed = self.remove.then(matches, given, context)
        # The next consequences of a rule look for the held match with the one given to this one.
        for match in found + removed:
            match.name = self.match_name
        self.append.then(matches, removed, context)


class AppendTags(Consequence):
    """
    Add tags to returned matches
    """

    def __init__(self, tags: list[str]) -> None:
        self.tags = tags
        self.remove = RemoveMatch()

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        removed = self.remove.then(matches, when_response, context)
        if is_iterable(removed):
            removed = list(removed)
            for match in removed:
                self._append_tags(match)
            matches.extend(removed)
        elif removed is not None:
            self._append_tags(removed)
            matches.append(removed)

    def _append_tags(self, match: Match) -> None:
        for tag in self.tags:
            if tag not in match.tags:
                match.tags.append(tag)


class RemoveTags(Consequence):
    """
    Remove tags from returned matches
    """

    def __init__(self, tags: list[str]) -> None:
        self.tags = tags
        self.remove = RemoveMatch()

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> Any:
        removed = self.remove.then(matches, when_response, context)
        if is_iterable(removed):
            removed = list(removed)
            for match in removed:
                self._remove_tags(match)
            matches.extend(removed)
        elif removed is not None:
            self._remove_tags(removed)
            matches.append(removed)

    def _remove_tags(self, match: Match) -> None:
        match.tags[:] = [tag for tag in match.tags if tag not in self.tags]


class Rules(list[CustomRule]):
    """
    list of rules ready to execute.
    """

    def __init__(self, *rules: CustomRule | type[CustomRule] | ModuleType) -> None:
        super().__init__()
        self.load(*rules)

    def load(self, *rules: CustomRule | type[CustomRule] | ModuleType) -> None:
        """
        Load rules from a Rule module, class or instance

        :param rules:
        :type rules:
        :return:
        :rtype:
        """
        for rule in rules:
            if inspect.ismodule(rule):
                self.load_module(rule)
            elif inspect.isclass(rule):
                self.load_class(rule)
            else:
                self._append_unique(cast("CustomRule", rule))

    def load_module(self, module: ModuleType) -> None:
        """
        Load a rules module

        :param module:
        :type module:
        :return:
        :rtype:
        """

        def predicate(member: Any) -> Any:
            return hasattr(member, "__module__") and member.__module__ == module.__name__ and inspect.isclass

        for _name, obj in inspect.getmembers(module, predicate):
            self.load_class(obj)

    def load_class(self, class_: type[CustomRule]) -> None:
        """
        Load a Rule class.

        :param class_:
        :type class_:
        :return:
        :rtype:
        """
        rule = class_()
        rule._class_registered = True
        self._append_unique(rule)

    def _append_unique(self, rule: CustomRule) -> None:
        if rule not in self:
            self.append(rule)

    def execute_all_rules(self, matches: Matches, context: dict[str, Any] | None) -> list[tuple[CustomRule, Any]]:
        """
        Execute all rules from this rules list. All when condition with same priority will be performed before
        calling then actions.

        :param matches:
        :type matches:
        :param context:
        :type context:
        :return:
        :rtype:
        """
        ret: list[tuple[CustomRule, Any]] = []
        registration_order = {id(rule): index for index, rule in enumerate(self)}
        for priority, priority_rules in groupby(sorted(self), lambda rule: rule.priority):
            sorted_rules = toposort_rules(list(priority_rules))  # Group by dependency graph toposort
            for rules_group in sorted_rules:
                sorted_group = sorted(rules_group, key=lambda rule: registration_order[id(rule)])
                group_log_level: int | None = None
                for rule in sorted_group:
                    if group_log_level is None or group_log_level < rule.log_level:
                        group_log_level = rule.log_level
                log(cast("int", group_log_level), "%s independent rule(s) at priority %s.", len(sorted_group), priority)
                for rule in sorted_group:
                    when_response = execute_rule(rule, matches, context)
                    if when_response is not None:
                        ret.append((rule, when_response))

        return ret


def execute_rule(rule: CustomRule, matches: Matches, context: dict[str, Any] | None) -> Any:
    """
    Execute the given rule.
    :param rule:
    :type rule:
    :param matches:
    :type matches:
    :param context:
    :type context:
    :return:
    :rtype:
    """
    if rule.enabled(context):
        log(rule.log_level, "Checking rule condition: %s", rule)
        when_response = rule.when(matches, context)
        if when_response:
            log(rule.log_level, "Rule was triggered: %s", when_response)
            log(rule.log_level, "Running rule consequence: %s %s", rule, when_response)
            rule.then(matches, when_response, context)
            return when_response
    else:
        log(rule.log_level, "Rule is disabled: %s", rule)
    return None


def toposort_rules(rules: list[CustomRule]) -> Iterator[set[CustomRule]]:
    """
    Sort given rules using toposort with dependency parameter.
    :param rules:
    :type rules:
    :return:
    :rtype:
    """
    graph: dict[CustomRule, set[CustomRule]] = {}
    rules_by_class: dict[type[CustomRule], list[CustomRule]] = {}
    for rule in rules:
        rules_by_class.setdefault(rule.__class__, []).append(rule)
    for rule in rules:
        if not is_iterable(rule.dependency) and rule.dependency:
            rule_dependencies = [rule.dependency]
        else:
            rule_dependencies = rule.dependency
        dependencies: set[CustomRule] = set()
        if rule_dependencies:
            for dependency in rule_dependencies:
                if not dependency:
                    continue
                if not inspect.isclass(dependency):
                    if any(candidate is dependency for candidate in rules):
                        dependencies.add(dependency)
                        continue
                    dependency = dependency.__class__
                if dependency is not rule.__class__:
                    dependencies.update(rules_by_class.get(dependency, ()))
        graph[rule] = dependencies
    return toposort(graph)
