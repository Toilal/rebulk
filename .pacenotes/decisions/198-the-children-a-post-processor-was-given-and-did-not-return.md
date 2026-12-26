---
issue: 198
date: 2026-12-25
paths: ["rebulk/pattern.py", "docs/usage.md"]
---
# The children a post processor was given and did not return keep the replaced match as their parent

**Why**: rebulk cannot tell a child the processor left out from one it replaced with a new match: making the copy their parent would return the originals beside the new ones. A processor that wants the link sets it itself, as `docs/usage.md` shows.

**Ruled out**: Making a copy the parent of every child it holds: in a chain with `every=True`, the children the processor replaced would be returned too.
