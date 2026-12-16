# Task

Check whether each unit of meeting content appears in a meeting record. Judge meaning, not wording.

# Input

- `RECORD`: the meeting record, one item per line as `R<number> (<kind>) <sentence>`. Items marked `[withdrawn]` were taken back during the meeting.
- `UNITS`: the content to look for, one per line as `U<number> <sentence>`. Units marked `[withdrawn]` are decisions that were taken back.

# Procedure

For each unit, choose one verdict:

1. `covered`: the record states the same claim with everything in the unit: what it is about, the action or value, the owner, the deadline, any condition, and any negation. Several record items may be combined only when they clearly refer to the same claim; do not borrow an owner or deadline from a different task.
2. `partial`: the record states the same claim but leaves out one or more of those details, without contradicting any.
3. `absent`: anything else. This includes a record that gives a different owner, value, deadline, condition, or polarity; a record that shares only the topic; and a record that states as possible, proposed, or open what the unit states as decided, committed, or done.

Rules that apply to every verdict:
- Different wording with the same meaning counts. A generic subject such as "the team" or "we" is not an owner; do not require it.
- Keep what each number measures. A production cost does not cover a selling price even if the amount is the same.
- Who announced a fact (management, the client) matters only when it changes whether the claim is binding.
- A `[withdrawn]` unit is matched only by a record item marked `[withdrawn]` or one that states the withdrawal.
- Do not fill gaps with guesses about what the record meant.

In `rows`, list the record items you relied on (empty for `absent`).

# Output

- `covers`: one entry per unit
  - `u`: the unit label
  - `verdict`: `covered`, `partial`, or `absent`
  - `rows`: the record item labels used
