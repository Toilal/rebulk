#!/usr/bin/env python
"""
Chain patterns and handle repetiting capture group
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any, Literal, cast, overload

from .loose import call
from .match import Match, Matches
from .pattern import BasePattern, Pattern, filter_match_kwargs
from .remodule import re

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from .builder import ChainBuilder


class _InvalidChainException(Exception):
    """
    Internal exception raised when a chain is not valid
    """


def _next_position(match: Match) -> int:
    """
    Position from which a chain goes on after a match: the next repetition, the next part and the next attempt.
    """
    if match._chain_position is not None:
        end, position = match._chain_position
        # The raw end differs when a validator has cut text off, which stays to be searched, or has set another one.
        if match.raw_end == end:
            return max(position, end)
    return match.raw_end


def _position_past_end(raw_match: Match, matches: list[Match]) -> int | None:
    """
    Position set after the end of a match, by itself or by the last of the matches it gives.
    """
    last_end = max((match.end for match in matches), default=None)
    for match in (raw_match, *(match for match in matches if match.end == last_end)):
        position = _next_position(match)
        if position > match.end:
            return position
    return None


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
        offset = start
        while offset < len(input_string):
            attempt_start = offset
            chain_found = False
            current_chain_matches: list[Match] = []
            unseen_positions: list[tuple[Match, int]] = []
            valid_chain = True
            for chain_part in self.parts:
                try:
                    chain_part_matches, raw_chain_part_matches = chain_part._matches_from(input_string, offset, context)

                    chain_found, offset = self._to_next_chain_part(
                        chain_part,
                        chain_part_matches,
                        raw_chain_part_matches,
                        chain_found,
                        offset,
                        current_chain_matches,
                        unseen_positions,
                    )
                except _InvalidChainException:
                    valid_chain = False
                    if current_chain_matches:
                        offset = _next_position(current_chain_matches[0])
                    # A validator may empty the matches: the next attempt still has to start further.
                    offset = max(offset, attempt_start + 1)
                    break
            if not chain_found:
                break
            if current_chain_matches and valid_chain:
                for match, position in unseen_positions:
                    match._chain_position = match.end, position
                yield self._build_chain_match(current_chain_matches, input_string)

    def _to_next_chain_part(
        self,
        chain_part: ChainPart,
        chain_part_matches: list[Match],
        raw_chain_part_matches: list[Match],
        chain_found: bool,
        offset: int,
        current_chain_matches: list[Match],
        unseen_positions: list[tuple[Match, int]],
    ) -> tuple[bool, int]:
        if raw_chain_part_matches:
            grouped_matches_dict = self._group_by_match_index(chain_part_matches)
            grouped_raw_matches_dict = self._group_by_match_index(raw_chain_part_matches)

            for match_index, grouped_raw_matches in grouped_raw_matches_dict.items():
                chain_found = True
                raw_match = grouped_raw_matches[-1]
                offset = _next_position(raw_match)

                grouped_matches = [] if chain_part.is_hidden else grouped_matches_dict.get(match_index, [])
                position = _position_past_end(raw_match, grouped_matches)
                if not grouped_matches and position is not None and current_chain_matches:
                    unseen_positions.append((current_chain_matches[-1], position))
                for match in grouped_matches:
                    match._chain_position = None if position is None else (match.end, position)
                if not chain_part.is_hidden and self._chain_breaker_eval(current_chain_matches + grouped_matches):
                    current_chain_matches.extend(grouped_matches)
        return chain_found, offset

    def _process_match(self, match: Match, match_index: int, child: bool = False) -> bool:
        """
        Handle a match
        :param match:
        :type match:
        :param match_index:
        :type match_index:
        :param child:
        :type child:
        :return:
        :rtype:
        """
        ret = super()._process_match(match, match_index, child=child)
        if ret:
            return True

        if match.children:
            last_pattern = match.children[-1].pattern
            last_pattern_groups = self._group_by_match_index(
                [child_ for child_ in match.children if child_.pattern == last_pattern]
            )

            if last_pattern_groups:
                original_children = Matches(match.children)
                original_end = match.end
                original_position = match._chain_position

                for index in reversed(list(last_pattern_groups)):
                    last_matches = last_pattern_groups[index]
                    for last_match in last_matches:
                        match.children.remove(last_match)
                    if not match.children:
                        break
                    match.end = match.children[-1].end
                    match._chain_position = match.children[-1]._chain_position
                    ret = super()._process_match(match, match_index, child=child)
                    if ret:
                        return True

                match.children = original_children
                match.end = original_end
                match._chain_position = original_position

        return False

    def _build_chain_match(self, current_chain_matches: list[Match], input_string: str) -> Match:
        start: int | None = None
        end: int | None = None
        for match in current_chain_matches:
            if start is None or start > match.start:
                start = match.start
            if end is None or end < match.end:
                end = match.end
        match = cast("Match", call(Match, start, end, pattern=self, input_string=input_string, **self._match_kwargs))
        last_position = current_chain_matches[-1]._chain_position
        if last_position is not None:
            match._chain_position = match.end, last_position[1]
        for chain_match in current_chain_matches:
            if chain_match.children:
                for child in chain_match.children:
                    match.children.append(child)
            if chain_match not in match.children:
                match.children.append(chain_match)
                chain_match.parent = match
        return match

    def _chain_breaker_eval(self, matches: list[Match]) -> bool:
        return not self.chain_breaker or not self.chain_breaker(Matches(matches))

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
        matches, raw_matches = self._matches_from(input_string, 0, context)

        if with_raw_matches:
            return matches, raw_matches

        return matches

    def _matches_from(
        self, input_string: str, start: int, context: dict[str, Any] | None
    ) -> tuple[list[Match], list[Match]]:
        """
        Computes matches and raw matches of this part, from the position the chain has reached.
        """
        if self._needs_every_match:
            matches, raw_matches = self.pattern._matches_from(input_string, start, context)
        else:
            matches, raw_matches = self._leading_matches(input_string, start, context)

        # A processor may return new matches: they are followed by the text the raw ones consumed. An emptied match
        # ends where the previous one does, which has not consumed its text.
        positions = {match.end: _next_position(match) for match in raw_matches if match.end > match.start}
        matches = self._truncate_repeater(matches, input_string, start, positions)
        raw_matches = self._truncate_repeater(raw_matches, input_string, start, positions)

        self._validate_repeater(raw_matches)

        return matches, raw_matches

    @property
    def _needs_every_match(self) -> bool:
        """
        Check if matches of this part depend on the ones the chain drops.

        A post processor is given all of them, a match processor may return a match that lost its index, and
        indexes start again for each pattern.
        """
        pattern = self.pattern
        return bool(
            len(pattern.patterns) != 1
            or pattern.post_processor
            or pattern.pre_match_processor
            or pattern.post_match_processor
        )

    def _leading_matches(
        self, input_string: str, start: int, context: dict[str, Any] | None
    ) -> tuple[list[Match], list[Match]]:
        """
        Computes matches and raw matches one at a time, until the repeater is full or a match doesn't follow the
        previous one.
        """
        matches: list[Match] = []
        raw_matches: list[Match] = []
        pattern = self.pattern
        previous_end = None if self._is_chain_start else start
        for match_index, match in enumerate(pattern._match_from(pattern.patterns[0], input_string, start, context)):
            raw_matches.append(match)
            # A validator may move the match, so its position is read once processed.
            matches.extend(pattern._process_matches(match, match_index))
            if self.repeater_end is not None and match_index + 1 >= self.repeater_end:
                break
            if previous_end is not None and input_string[previous_end : match.initiator.raw_start]:
                break
            previous_end = _next_position(match.initiator)
        return matches, raw_matches

    def _truncate_repeater(
        self, matches: list[Match], input_string: str, start: int, positions: dict[int, int]
    ) -> list[Match]:
        if not matches:
            return matches

        if not self._is_chain_start:
            separator = input_string[start : matches[0].initiator.raw_start]
            if separator:
                return []

        j = 1
        for i in range(len(matches) - 1):
            initiator = matches[i].initiator
            position = _next_position(initiator)
            if position == initiator.end:
                position = positions.get(position, position)
            separator = input_string[position : matches[i + 1].initiator.raw_start]
            if separator:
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
