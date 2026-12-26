---
issue: 172
date: 2026-12-25
paths: ["rebulk/chain.py", "docs/usage.md"]
---
# A chain goes on from the end of the last match of a nested chain, not after the text its last part took

**Why**: Going on after the text, as a part directly in the chain does, would silently lose the matches of the chains that rely on this end: a nested chain that ends with `(?P<digit>\d)-?` and `children=True`, followed by `-x`, is found on `1-x`. rebulk 6.0.6 gives the same results. A `raw_end` set by a validator makes the outer chain go on after the text.

**Ruled out**: Going on after all the text the last part took: more consistent with a part directly in the chain, but it breaks these chains without an error.
