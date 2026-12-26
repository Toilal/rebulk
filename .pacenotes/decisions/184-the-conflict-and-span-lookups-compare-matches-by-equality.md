---
issue: 184
date: 2026-12-25
paths: ["rebulk/match.py"]
---
# The conflict and span lookups compare matches by equality, not by identity

**Why**: Two matches with the same span, value, name and parent are equal whatever their tags, and `conflicting` gives only the first one that the predicate accepts. `at_span` does the same with the matches at the end of the span, but gives all those at its start. The conflict solver relies on it: given both equal matches, it decides otherwise.

**Ruled out**: Comparing by identity, which gives both equal matches: `Show 102x03` then loses its season in guessit.
