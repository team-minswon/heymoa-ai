# Task

Check whether each unit of meeting content appears in a meeting record. Judge meaning, not wording.

# Input

- `RECORD`: the meeting record, one item per line as `R<number> (<kind>) <sentence>`. Items marked `[withdrawn]` were taken back during the meeting.
- `UNITS`: the content to look for, one per line as `U<number> <sentence>`.

# Procedure

For each unit, choose one verdict:

1. `covered`: one or more record items together state everything in the unit: the subject, the action or value, the owner, the deadline, any condition, and any negation. Different wording with the same meaning counts.
2. `partial`: the record has the unit's subject, but at least one of the owner, deadline, condition, value, or negation is missing or different.
3. `absent`: neither of the above. A record item that says the opposite of the unit is also `absent`.

A unit about a withdrawn decision is `covered` only by a record item that is also marked `[withdrawn]` or that states the withdrawal. Do not fill gaps with guesses about what the record meant. In `rows`, list the record items you relied on (empty for `absent`).

# Output

- `covers`: one entry per unit
  - `u`: the unit label
  - `verdict`: `covered`, `partial`, or `absent`
  - `rows`: the record item labels used
