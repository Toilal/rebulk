---
issue: 209
date: 2026-12-27
paths: ["rebulk/utils.py", "rebulk/match.py", "rebulk/rules.py"]
---
# Values are told apart by their hash only for known types

**Why**: A class may give other hashes to equal values: in guessit, `1GB` and `1.0GB` are equal sizes with other hashes. Only the types of Python known to give equal values the same hash are told apart by it; the other values are compared one by one.

**Ruled out**: Trusting the hash of any value: `conflicting` then gives two equal sizes instead of one, and `to_dict` repeats a size.
