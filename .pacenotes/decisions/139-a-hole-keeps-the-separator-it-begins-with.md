---
issue: 139
date: 2026-12-25
paths: ["rebulk/match.py"]
---
# A hole keeps the separator it begins with

**Why**: A separator met while no hole is open, right after a match for instance, opens a hole that begins with it: `-` cuts `a--b` into `a` and `-b`. guessit relies on it: it finds a release group by looking for a hole that starts with `-`.

**Ruled out**: Leaving the separators out at the start of the holes: `Ant-Man…x264-NTG` then gives the group `Ant` instead of `NTG`, and 6 tests of guessit fail.
