---
issue: 136
date: 2026-12-25
paths: ["rebulk/chain.py"]
---
# A chain goes on after the last declared of the patterns that match at the same position

**Why**: All the matches found at one position are one repetition, and the last pattern declared says where it ends: on `12x`, `string("12", "1")` then `string("2x")` is found, `string("1", "12")` then `string("2x")` is not. The user chooses with the order of declaration, and rebulk 6.0.6 gives the same results.

**Ruled out**: Going on after the longest match, or the shortest: neither finds everything, since a chain never gives back the text it took, and each loses chains that are found today.
