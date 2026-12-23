---
issue: 109
date: 2026-12-23
paths: ["rebulk/utils.py"]
---
# Ignoring case, string patterns count İ as i

**Why**: Counting `İ` as `i` keeps lengths unchanged, so the start, end and value of a match are right without converting anything. `re.IGNORECASE` matches `İ` with `i` too; other characters it equates, such as `ı` and `i`, are not covered.

**Ruled out**: - Converting indices back to the input: the end comes from the pattern's length, so it stays wrong when `İ` is written differently in both. - Replacing `İ` on every call: 8 to 19% slower on short inputs. - Matching the decomposed form, `i` and U+0307: `re.IGNORECASE` does not either.
