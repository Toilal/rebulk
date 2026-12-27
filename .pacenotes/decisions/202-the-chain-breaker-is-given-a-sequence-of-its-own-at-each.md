---
issue: 202
date: 2026-12-27
paths: ["rebulk/chain.py", "rebulk/match.py"]
---
# The chain breaker is given a sequence of its own at each repeat

**Why**: A breaker may keep or change the sequences it is given, and may read any match of the chain. Copying the list of matches with its lookups by name and tag costs little enough for the time to follow the number of repeats.

**Ruled out**: Extending one sequence along the chain: a breaker that keeps it would see it change at the next repeat. Copying the lookups by position too: they have an entry for each match, so copying them takes as long as building them, and a breaker that uses them stays as slow as it was.
