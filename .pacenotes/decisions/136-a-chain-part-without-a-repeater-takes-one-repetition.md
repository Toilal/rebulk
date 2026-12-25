---
issue: 136
date: 2026-12-25
paths: ["rebulk/chain.py"]
---
# A chain part without a repeater takes one repetition, whatever the number of its patterns

**Why**: `string("1", "2")` in a chain reads as `(?:1|2)`: without a repeater, it is found once, like a part with one pattern. `repeater("+")` or `repeater("{1,2}")` takes `12` whole.

**Ruled out**: One match of each pattern: `string("a")` then `string("1", "2")` finds `a12`, but nothing in `a21`, so the result depends on the order of declaration.
