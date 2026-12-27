#!/usr/bin/env python
"""
Chain patterns and handle repetiting capture group
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast, overload

from .loose import call
from .match import Match, Matches
from .pattern import (
    BasePattern,
    Pattern,
    RePattern,
    StringPattern,
    _adopt_children,
    filter_match_kwargs,
    next_position,
    position_past_end,
)
from .remodule import re

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from .builder import ChainBuilder


class _InvalidChainException(Exception):
    """
    Internal exception raised when a chain is not valid
    """


@dataclass(eq=False)
class _ChainStep:
    """
    What a part of a chain matched at once: one of its repetitions, with the matches it gives to the chain.
    """

    part: ChainPart
    match_index: int
    raw_start: int
    # Where the chain goes on after this step.
    offset: int
    matches: list[Match]
    # Set when the text consumed goes past the end of the matches.
    position: int | None
    # Rank among the steps dropped to shorten the match.
    rank: int = 0


class _LeadingParts:
    """
    Searches the parts a chain may start with: its first required part, and the optional ones before it.

    The position where a part, or each of its patterns, is first found is kept until the chain has passed it.
    """

    def __init__(self, input_string: str, context: dict[str, Any] | None) -> None:
        self._input_string = input_string
        self._context = context
        self._found: dict[ChainPart, tuple[int, list[int]]] = {}
        self._first_positions: dict[tuple[ChainPart, int], tuple[int, int | None]] = {}

    def for_nested_chain(self) -> _LeadingParts:
        """
        Searches for the attempts of a nested chain, which call the functions again: these only see the text after it.
        """
        nested = _LeadingParts(self._input_string, self._context)
        nested._first_positions = self._first_positions
        return nested

    def positions(self, chain: Chain, start: int) -> list[int]:
        """
        Positions where the leading parts of a chain are first found, in order.
        """
        return sorted({position for part in chain._leading_parts for position in self._part_positions(part, start)})

    def _part_positions(self, part: ChainPart, start: int) -> list[int]:
        pattern = part.pattern
        if _is_searched_as_chain(pattern):
            return self.positions(pattern, start)

        searched_from, positions = self._found.get(part, (start + 1, []))
        if searched_from <= start and (
            positions == [start] or (not _depends_on_start(pattern) and (not positions or positions[0] > start))
        ):
            return positions

        found = [self.first_position(part, index, start) for index in range(len(pattern.patterns))]
        positions = sorted(position for position in found if position is not None)[:1]
        self._found[part] = start, positions
        return positions

    def first_position(self, part: ChainPart, index: int, start: int) -> int | None:
        """
        Position where one of the patterns of a part is first found from a position, if any.
        """
        searched_from, position = self._first_positions.get((part, index), (start + 1, None))
        if searched_from <= start and (position is None or position >= start):
            return position
        pattern = part.pattern
        base_pattern = pattern.patterns[index]
        position = next((match.raw_start for match in self._search(pattern, base_pattern, start)), None)
        if _is_found_from_anywhere_before(pattern, base_pattern):
            self._first_positions[part, index] = start, position
        return position

    def _search(self, pattern: Pattern, base_pattern: Any, start: int) -> Iterator[Match]:
        matches = pattern._match_from(base_pattern, self._input_string, start, self._context)
        # A function may return its matches in any order.
        return iter(sorted(matches, key=lambda match: match.raw_start)) if _depends_on_start(pattern) else matches

    def matches_at(self, part: ChainPart, position: int) -> tuple[list[Match], list[Match]]:
        """
        Computes matches and raw matches of a leading part expected at a position.
        """
        pattern = part.pattern
        found: Iterator[Match] | None = None
        searched_from = position
        is_found = self._part_positions(part, position)[:1] == [position]
        if is_found and _is_searched_as_chain(pattern):
            found = pattern._attempts_from(self._input_string, position, self._context, self, contiguous=True)
            if part._has_processor:
                is_found = next(found, None) is not None
                found = None
        elif is_found:
            searched_from = self._found[part][0] if _depends_on_start(pattern) else position
            if len(pattern.patterns) == 1 and not part._has_processor:
                found = self._search(pattern, pattern.patterns[0], searched_from)
        if not is_found:
            return [], []
        matches, raw_matches = part._matches_from(
            self._input_string, position, self._context, self, found, searched_from
        )
        part._validate_repeater(raw_matches)
        return matches, raw_matches


class _BuiltState:
    """
    State of a match before its processor and its validator change it.
    """

    def __init__(self, match: Match) -> None:
        self._match = match
        self.span = match.span
        self._attributes = dict(vars(match))
        self._tags = list(match.tags)
        self._children = list(match._children or ())

    def restore(self) -> None:
        vars(self._match).update(self._attributes)
        self._match.tags = list(self._tags)
        # Without children, only a chain match would compute them again.
        if self._children or (self._match._chain_content and self._match._children is not None):
            self._match._children = Matches(self._children, self._match.input_string)
        else:
            self._match._children = None


class _ChainContent:
    """
    What a chain match is made of, shared by its copies.

    Its children are only computed when they are read. Their states are then kept, since a processor or a validator
    has to read them to change them.
    """

    def __init__(self, match: Match, matches: list[Match], steps: list[_ChainStep]) -> None:
        self._match = match
        self._steps = steps
        self._states: dict[int, _BuiltState] = {}
        self.dropped = 0
        self._children: list[Match] | None = self._collect(matches)
        self._given: Matches | None = None

    def _collect(self, matches: list[Match]) -> list[Match]:
        children: list[Match] = []
        added: set[int] = set()
        for match in matches:
            given = list(match._children or ())
            children.extend(given)
            added.update(map(id, given))
            if id(match) not in added:
                children.append(match)
                added.add(id(match))
                match.parent = self._match
        return children

    @property
    def steps(self) -> list[_ChainStep]:
        return [step for step in self._steps if step.rank >= self.dropped]

    def read_children(self, input_string: str | None) -> Matches:
        if self._given is None:
            children = self._children
            if children is None:
                children = self._collect([match for step in self.steps for match in step.matches])
            self._keep_states()
            self._given = Matches(children, input_string)
        return self._given

    def set_parent(self, match: Match) -> None:
        """
        Make a copy of the match the parent of the children, once they are computed.
        """
        children = self._children if self._given is None else self._given
        _adopt_children(match, children or (), {id(self._match)})
        self._match = match

    def _keep_states(self) -> None:
        if not self._states:
            self._states = {id(part): _BuiltState(part) for part in self._parts()}

    def _parts(self) -> Iterator[Match]:
        for match in (match for step in self.steps for match in step.matches):
            yield match
            yield from match._children or ()

    def shorten(self, match: Match) -> Iterator[None]:
        """
        Turn a match into each shorter one, from the state it is in, then back into its last whole state.
        """
        self._match = match
        built = {**vars(match), "tags": list(match.tags)}
        self._states = {}
        if match._children is not None:
            self._keep_states()
        yield
        refused = dict(vars(match))
        whole = self._children, self._given
        for shortened, (start, end, position) in enumerate(self._drop_steps()):
            self._match = match
            self._restore_states()
            if self._states or not shortened:
                self._collect([match for step in self.steps for match in step.matches])
            vars(match).update(built, tags=list(built["tags"]), _children=None, _raw_start=None, _raw_end=None)
            match.start, match.end = start, end
            match._chain_position = None if position is None else (end, position)
            yield
        self.dropped = 0
        self._children, self._given = whole
        vars(match).update(refused)

    def _restore_states(self) -> None:
        if self._states:
            for part in self._parts():
                self._states[id(part)].restore()

    def _built_span(self, match: Match) -> tuple[int, int]:
        state = self._states.get(id(match))
        return state.span if state else match.span

    def _drop_steps(self) -> Iterator[tuple[int, int, int | None]]:
        """
        Drop the steps one at a time, from the end of the string, and give the span and the position of what is left.

        It stops at the first part that would have fewer repetitions than its repeater asks for.
        """
        steps = self._steps = self.steps
        self.dropped = 0
        self._children = None
        parts = [list(part_steps) for _, part_steps in itertools.groupby(steps, lambda step: id(step.part))]
        # A function may return its matches in any order.
        order = [
            step
            for part_steps in reversed(parts)
            for step in sorted(part_steps, key=lambda step: (step.raw_start, step.offset), reverse=True)
        ]
        for rank, step in enumerate(order):
            step.rank = rank
        indexes = {id(step): index for index, step in enumerate(_by_position(steps))}
        left: list[tuple[int, int, int | None] | None] = []
        start, end = len(self._match.input_string or ""), -1
        last: tuple[int, int | None] = (-1, None)
        for step in reversed(order):
            left.append((start, end, last[1]) if step.matches and end >= 0 else None)
            for match in step.matches:
                built_start, built_end = self._built_span(match)
                start, end = min(start, built_start), max(end, built_end)
            if step.position is not None and indexes[id(step)] > last[0]:
                last = indexes[id(step)], step.position
        for dropped, extent in enumerate(itertools.islice(reversed(left), self._count_droppable(order)), 1):
            if extent is not None:
                self.dropped = dropped
                self._given = None
                yield extent

    @staticmethod
    def _count_droppable(order: list[_ChainStep]) -> int:
        """
        Count the steps to drop, in order, before a part has fewer repetitions than its repeater asks for.

        Repetitions are counted by index, as the repeater does: several patterns may match in the same one.
        """
        droppable = 0
        for part, part_steps in itertools.groupby(order, lambda step: step.part):
            steps = list(part_steps)
            droppable += len(steps)
            required: int = part.repeater_start
            if required:
                enough = (kept for kept, step in enumerate(reversed(steps), 1) if step.match_index >= required - 1)
                # A function may return its matches in any order: the last index alone is not enough.
                return droppable - max(required, next(enough))
        return droppable


def _by_position(steps: list[_ChainStep]) -> list[_ChainStep]:
    """
    Sort the steps that belong to the same repetition by the position where they end, whatever their declaration order.
    """
    repetitions = itertools.groupby(steps, lambda step: (id(step.part), step.match_index))
    return [step for _, repetition in repetitions for step in sorted(repetition, key=lambda step: step.offset)]


def _is_searched_as_chain(pattern: Pattern) -> bool:
    return type(pattern)._match_from is Chain._match_from


def _depends_on_start(pattern: Pattern) -> bool:
    """
    Check if a pattern is only given the text that follows the position it is searched from.
    """
    return type(pattern)._match_from is Pattern._match_from


def _is_found_from_anywhere_before(pattern: Pattern, base_pattern: Any) -> bool:
    """
    Check if the first match of a base pattern is the same whatever the position before it the search starts from.
    """
    search = type(pattern)._match_from
    if search is RePattern._match_from:
        # These depend on where the search starts, or set the start of the match after it: \G, \K, (*SKIP).
        return not re.search(r"\\[GK]|\(\*", base_pattern.pattern)
    return search is StringPattern._match_from


class Chain(Pattern):
    """
    Definition of a pattern chain to search for.

    A ``Chain`` is a matchable :class:`~rebulk.pattern.Pattern`. It is assembled
    through a :class:`~rebulk.builder.ChainBuilder` (returned by ``Builder.chain``),
    which appends :class:`ChainPart` instances to :attr:`parts`.
    """

    def __init__(
        self,
        chain_breaker: Callable[[Matches], bool] | None = None,
        **kwargs: Any,
    ) -> None:
        call(Pattern.__init__, self, **kwargs)
        self._kwargs = kwargs
        self._match_kwargs = filter_match_kwargs(kwargs)
        self.chain_breaker: Callable[[Matches], bool] | None
        if callable(chain_breaker):
            self.chain_breaker = chain_breaker
        else:
            self.chain_breaker = None
        self.parts: list[ChainPart] = []

    def _match(
        self,
        pattern: Any,
        input_string: str,
        context: dict[str, Any] | None = None,
    ) -> Iterator[Match]:
        return Chain._match_from(self, pattern, input_string, 0, context)

    def _match_from(
        self, pattern: Any, input_string: str, start: int, context: dict[str, Any] | None
    ) -> Iterator[Match]:
        return self._attempts_from(input_string, start, context, _LeadingParts(input_string, context))

    @property
    def _leading_parts(self) -> list[ChainPart]:
        """
        Parts a match may start with: the first required one, and the optional ones before it.
        """
        optional = itertools.takewhile(lambda part: not part.repeater_start, self.parts)
        return self.parts[: len(list(optional)) + 1]

    def _attempts_from(
        self,
        input_string: str,
        start: int,
        context: dict[str, Any] | None,
        leading: _LeadingParts,
        contiguous: bool = False,
    ) -> Iterator[Match]:
        """
        Computes unprocessed matches from a position of the input, up to the first attempt giving none if contiguous.
        """
        # A single leading part is searched further by the attempt itself.
        leading_parts = self._leading_parts if contiguous or len(self._leading_parts) > 1 else []
        positions: list[int] = []
        retries: list[int] = []
        offset = start
        while offset < len(input_string):
            if leading_parts:
                positions = leading.positions(self, offset)
                if not positions:
                    break
                offset = positions[0]
            attempt_start = offset
            current_chain_matches: list[Match] = []
            steps: list[_ChainStep] = []
            retry_position: int | None = None
            valid_chain = True
            for chain_part in self.parts:
                try:
                    chain_part_matches, raw_chain_part_matches = (
                        leading.matches_at(chain_part, offset)
                        if chain_part in leading_parts
                        else chain_part._matches_from(input_string, offset, context, leading)
                    )
                    if retry_position is None and raw_chain_part_matches:
                        _, retry_position = min(
                            (match.initiator.raw_start, next_position(match)) for match in raw_chain_part_matches
                        )
                    chain_part._validate_repeater(raw_chain_part_matches)

                    offset = self._to_next_chain_part(
                        chain_part,
                        chain_part_matches,
                        raw_chain_part_matches,
                        offset,
                        input_string,
                        current_chain_matches,
                        steps,
                    )
                except _InvalidChainException:
                    valid_chain = False
                    if retry_position is not None:
                        offset = retry_position
                    break
            if retry_position is None and not leading_parts:
                break
            # A validator may move the end of a match back: the next attempt still has to start further.
            offset = max(offset, attempt_start + 1)
            is_match = bool(current_chain_matches) and valid_chain
            if is_match:
                match = self._build_chain_match(current_chain_matches, steps, input_string)
                yield match
                content = match._chain_content
                if content and content.dropped:
                    offset = max(attempt_start + 1, *(step.offset for step in content.steps))
            elif contiguous:
                break
            retries = [position for position in {offset, *positions, *retries} if position > attempt_start]
            if not is_match:
                # The text consumed may hide the position where another leading part is found.
                offset = min(retries)

    def _to_next_chain_part(
        self,
        chain_part: ChainPart,
        chain_part_matches: list[Match],
        raw_chain_part_matches: list[Match],
        offset: int,
        input_string: str,
        current_chain_matches: list[Match],
        steps: list[_ChainStep],
    ) -> int:
        if raw_chain_part_matches:
            grouped_matches_dict = self._group_by_match_index(chain_part_matches)
            grouped_raw_matches_dict = self._group_by_match_index(raw_chain_part_matches)
            breaker = None if chain_part.is_hidden else self.chain_breaker
            accepted = Matches(current_chain_matches, input_string) if breaker else None

            for match_index, grouped_raw_matches in grouped_raw_matches_dict.items():
                offset = next_position(grouped_raw_matches[-1])

                grouped_matches = [] if chain_part.is_hidden else grouped_matches_dict.get(match_index, [])
                new_steps = self._steps_of(chain_part, grouped_raw_matches, grouped_matches)
                # The breaker may keep or change the sequence it is given.
                refused = (
                    breaker is not None
                    and accepted is not None
                    and breaker(accepted._followed_by(grouped_matches, current_chain_matches + grouped_matches))
                )
                if not refused:
                    current_chain_matches.extend(grouped_matches)
                    if accepted is not None:
                        accepted.extend(grouped_matches)
                elif grouped_matches:
                    for step in new_steps:
                        step.matches, step.position = [], None
                steps.extend(new_steps)
        return offset

    @staticmethod
    def _steps_of(chain_part: ChainPart, raw_matches: list[Match], matches: list[Match]) -> list[_ChainStep]:
        """
        Steps of the raw matches of a part that share an index: there are several when the part has several patterns.
        """
        steps = [
            _ChainStep(chain_part, raw.match_index, raw.raw_start, next_position(raw), [], None) for raw in raw_matches
        ]
        for match in matches:
            initiator = match.initiator._replaced or match.initiator
            # A match without its raw match goes with the one it follows.
            index = max(
                range(len(steps)),
                key=lambda i: (
                    raw_matches[i] is initiator,
                    raw_matches[i].raw_start <= initiator.raw_start,
                    raw_matches[i].raw_start,
                ),
            )
            steps[index].matches.append(match)
        for raw, step in zip(raw_matches, steps, strict=True):
            step.position = position_past_end(raw, step.matches)
            for match in step.matches:
                match._chain_position = None if step.position is None else (match.end, step.position)
        return steps

    def _accept_match(self, match: Match, match_index: int) -> Match | None:
        content = match._chain_content
        if content is None:
            return super()._accept_match(match, match_index)
        for _ in content.shorten(match):
            processed = self._process_match_processor(match, self.pre_match_processor)
            if not content.dropped and not processed:
                break
            if content.dropped and (not isinstance(processed, Match) or processed.end <= processed.start):
                continue
            # A match that already has children was made their parent with its processor.
            if processed is not match and processed._children is None and processed._chain_content is content:
                content.set_parent(processed)
            if self._process_match(processed, match_index):
                # An outer chain needs the children of its own matches.
                processed.children = processed.children
                return processed
        return None

    def _build_chain_match(
        self, current_chain_matches: list[Match], steps: list[_ChainStep], input_string: str
    ) -> Match:
        start = min(match.start for match in current_chain_matches)
        end = max(match.end for match in current_chain_matches)
        match = cast("Match", call(Match, start, end, pattern=self, input_string=input_string, **self._match_kwargs))
        positions = [step.position for step in _by_position(steps) if step.position is not None]
        match._chain_position = (end, positions[-1]) if positions else None
        match._chain_content = _ChainContent(match, current_chain_matches, steps)
        return match

    @staticmethod
    def _group_by_match_index(matches: Iterable[Match]) -> dict[int, list[Match]]:
        grouped_matches_dict: dict[int, list[Match]] = {}
        # groupby only groups consecutive equal keys, so sort by match_index first
        # to avoid splitting (and overwriting) groups when matches are unordered.
        sorted_matches = sorted(matches, key=lambda m: m.match_index)
        for match_index, match in itertools.groupby(sorted_matches, lambda m: m.match_index):
            grouped_matches_dict[match_index] = list(match)
        return grouped_matches_dict

    @property
    def match_options(self) -> dict[str, Any]:
        return {}

    @property
    def patterns(self) -> list[Chain]:
        return [self]

    def __repr__(self) -> str:
        defined = ""
        if self.defined_at:
            defined = f"@{self.defined_at}"
        return f"<{self.__class__.__name__}{defined}:{self.parts}>"


class ChainPart(BasePattern):
    """
    Part of a pattern chain.
    """

    def __init__(self, builder: ChainBuilder, pattern: Any) -> None:
        self._builder = builder
        self.pattern = pattern
        self.repeater_start: int = 1
        self.repeater_end: int | None = 1
        self._hidden = False

    @property
    def _chain(self) -> Chain:
        return self._builder._chain

    @property
    def _is_chain_start(self) -> bool:
        return self._chain.parts[0] == self

    @overload
    def matches(
        self,
        input_string: str,
        context: dict[str, Any] | None,
        with_raw_matches: Literal[True],
    ) -> tuple[list[Match], list[Match]]: ...

    @overload
    def matches(
        self,
        input_string: str,
        context: dict[str, Any] | None = ...,
        *,
        with_raw_matches: Literal[True],
    ) -> tuple[list[Match], list[Match]]: ...

    @overload
    def matches(
        self,
        input_string: str,
        context: dict[str, Any] | None = ...,
        with_raw_matches: Literal[False] = ...,
    ) -> list[Match]: ...

    def matches(
        self,
        input_string: str,
        context: dict[str, Any] | None = None,
        with_raw_matches: bool = False,
    ) -> list[Match] | tuple[list[Match], list[Match]]:
        matches, raw_matches = self._matches_from(input_string, 0, context, _LeadingParts(input_string, context))
        self._validate_repeater(raw_matches)

        if with_raw_matches:
            return matches, raw_matches

        return matches

    def _matches_from(
        self,
        input_string: str,
        start: int,
        context: dict[str, Any] | None,
        leading: _LeadingParts,
        found: Iterator[Match] | None = None,
        searched_from: int | None = None,
    ) -> tuple[list[Match], list[Match]]:
        """
        Computes matches and raw matches of this part, from the position the chain has reached.

        They may be already found, by a search from a position before this one.
        """
        pattern = self.pattern
        if searched_from is None:
            searched_from = start
        if len(pattern.patterns) > 1:
            repetitions = self._repetitions(input_string, searched_from, context, leading)
        else:
            if found is None:
                if _is_searched_as_chain(pattern):
                    contiguous = not (self._is_chain_start or self._has_processor)
                    found = pattern._attempts_from(input_string, start, context, leading.for_nested_chain(), contiguous)
                else:
                    found = pattern._match_from(pattern.patterns[0], input_string, searched_from, context)
            repetitions = ([match] for match in found)
        matches, raw_matches = self._leading_matches(repetitions, input_string, start)

        # Emptied matches are missing from the matches, but their text is no gap between the other ones.
        emptied = {
            match.raw_start: next_position(match)
            for match in (raw_match.initiator for raw_match in raw_matches)
            if match.raw_end <= match.raw_start < next_position(match)
        }
        # A repetition of several patterns spans from its first match to the end of the last one, even when these are
        # missing from the matches.
        spans: dict[int, tuple[int, int]] = {}
        if len(self.pattern.patterns) > 1:
            for match in raw_matches:
                first, _ = spans.get(match.match_index, (match.raw_start, 0))
                spans[match.match_index] = min(first, match.raw_start), next_position(match)
        matches = self._truncate_repeater(matches, start, emptied, spans)
        raw_matches = self._truncate_repeater(raw_matches, start, emptied, spans)

        return matches, raw_matches

    @property
    def _has_processor(self) -> bool:
        """
        Check if a processor may move the matches of this part, over text where none is found, or reorder them.
        """
        pattern = self.pattern
        return bool(pattern.pre_match_processor or pattern.post_match_processor or pattern.post_processor)

    def _repetitions(
        self, input_string: str, start: int, context: dict[str, Any] | None, leading: _LeadingParts
    ) -> Iterator[list[Match]]:
        """
        Computes unprocessed matches of several patterns, one repetition at a time: all the ones found at the first
        position where any pattern matches, from the end of the previous repetition.

        This end is read once the matches given are processed, since a validator may move it.
        """
        pattern = self.pattern

        def by_start(matches: Iterable[Match]) -> Iterator[tuple[int, Iterator[Match]]]:
            return itertools.groupby(matches, lambda match: match.raw_start)

        # A function is only called once: it returns all its matches, in any order.
        returned = [
            by_start(sorted(pattern._match_from(base, input_string, start, context), key=lambda match: match.raw_start))
            for base in (pattern.patterns if _depends_on_start(pattern) else ())
        ]

        def search(index: int, position: int) -> list[Match]:
            if returned:
                return next((list(found) for found_at, found in returned[index] if found_at >= position), [])
            # Going on with the previous search would miss a match that starts inside the last one it gave.
            base = pattern.patterns[index]
            searched_from: int | None = position
            if _is_found_from_anywhere_before(pattern, base):
                searched_from = leading.first_position(self, index, position)
            if searched_from is None:
                return []
            matches = pattern._match_from(base, input_string, searched_from, context)
            return list(itertools.islice((match for match in matches if match.raw_start >= position), 1))

        found = [search(index, start) for index in range(len(pattern.patterns))]
        while any(found):
            # Read before the matches are processed: a validator may move a start past the end of the repetition.
            starts = [matches[0].raw_start if matches else None for matches in found]
            position = min(found_at for found_at in starts if found_at is not None)
            repetition = [
                match
                for matches, found_at in zip(found, starts, strict=True)
                if found_at == position
                for match in matches
            ]
            yield repetition
            end = max(next_position(repetition[-1]), position + 1)
            found = [
                matches if found_at is None or found_at >= end else search(index, end)
                for index, (matches, found_at) in enumerate(zip(found, starts, strict=True))
            ]

    def _leading_matches(
        self, repetitions: Iterator[list[Match]], input_string: str, start: int
    ) -> tuple[list[Match], list[Match]]:
        """
        Computes matches and raw matches one repetition at a time, until the repeater is full or a repetition doesn't
        follow the previous one. A post processor is given all of them.
        """
        matches: list[Match] = []
        raw_matches: list[Match] = []
        pattern = self.pattern
        previous_end = None if self._is_chain_start else start
        for match_index, repetition in enumerate(repetitions):
            raw_matches.extend(repetition)
            for match in repetition:
                matches.extend(pattern._process_matches(match, match_index))
            if pattern.post_processor:
                continue
            if self.repeater_end is not None and match_index + 1 >= self.repeater_end:
                break
            # A validator may move the matches, so their positions are read once processed.
            raw_start = min(match.initiator.raw_start for match in repetition)
            if previous_end is not None and input_string[previous_end:raw_start]:
                break
            previous_end = next_position(repetition[-1].initiator)
        return pattern._post_process_matches(matches, raw_matches), raw_matches

    def _truncate_repeater(
        self, matches: list[Match], start: int, emptied: dict[int, int], spans: dict[int, tuple[int, int]]
    ) -> list[Match]:
        def span(match: Match) -> tuple[int, int]:
            found = match.initiator._replaced or match.initiator
            return spans.get(match.match_index) or (found.raw_start, next_position(found))

        def position_after(match: Match) -> int:
            return max(span(match)[1], match.initiator._merged_position or 0)

        def is_gap(position: int, following: Match) -> bool:
            while position in emptied:
                position = emptied[position]
            return position < span(following)[0]

        if not matches:
            return matches

        if not self._is_chain_start and is_gap(start, matches[0]):
            return []

        j = 1
        for i in range(len(matches) - 1):
            if is_gap(position_after(matches[i]), matches[i + 1]):
                break
            j += 1
        truncated = matches[:j]
        if self.repeater_end is not None:
            truncated = [m for m in truncated if m.match_index < self.repeater_end]
        return truncated

    def _validate_repeater(self, matches: list[Match]) -> None:
        max_match_index = -1
        if matches:
            max_match_index = max(m.match_index for m in matches)
        if max_match_index + 1 < self.repeater_start:
            raise _InvalidChainException

    def chain(self) -> ChainBuilder:
        """
        Nest another patterns chain, using configuration from this chain.
        """
        return self._builder.chain()

    def hidden(self, hidden: bool = True) -> ChainPart:
        """
        Hide chain part results from global chain result

        :param hidden:
        :type hidden:
        :return:
        :rtype:
        """
        self._hidden = hidden
        return self

    @property
    def is_hidden(self) -> bool:
        """
        Check if the chain part is hidden
        :return:
        :rtype:
        """
        return self._hidden

    def regex(self, *pattern: Any, **kwargs: Any) -> ChainPart:
        """
        Add re pattern to the chain.
        """
        return self._builder.regex(*pattern, **kwargs)

    def functional(self, *pattern: Any, **kwargs: Any) -> ChainPart:
        """
        Add functional pattern to the chain.
        """
        return self._builder.functional(*pattern, **kwargs)

    def string(self, *pattern: Any, **kwargs: Any) -> ChainPart:
        """
        Add string pattern to the chain.
        """
        return self._builder.string(*pattern, **kwargs)

    def close(self) -> Any:
        """
        Close the chain builder to continue registering other patterns

        :return:
        :rtype:
        """
        return self._builder.close()

    def repeater(self, value: Any) -> ChainPart:
        """
        Define the repeater of the current chain part.

        :param value:
        :type value:
        :return:
        :rtype:
        """
        try:
            value = int(value)
            self.repeater_start = value
            self.repeater_end = value
            return self
        except ValueError:
            pass
        if value == "+":
            self.repeater_start = 1
            self.repeater_end = None
        if value == "*":
            self.repeater_start = 0
            self.repeater_end = None
        elif value == "?":
            self.repeater_start = 0
            self.repeater_end = 1
        else:
            match = re.match(r"\{\s*(\d*)\s*(,?)\s*(\d*)\s*\}", value)
            if match:
                start = match.group(1)
                end = match.group(3)
                if not match.group(2) and not end:
                    end = start
                if start or end:
                    self.repeater_start = int(start) if start else 0
                    self.repeater_end = int(end) if end else None
        return self

    def __repr__(self) -> str:
        return f"{self.pattern}({{{self.repeater_start},{self.repeater_end}}})"
