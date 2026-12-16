# Task

Compare a Korean benchmark case with its English translation and list every place where the meaning changed.

# Input

`PAIRS`: one item per line as `<id> [<field>] KO: <Korean> || EN: <English>`.

# Procedure

Check each pair for these changes only:
- a name, owner, or speaker label changed, or the same Korean string was translated two different ways
- a date, deadline, number, or unit changed
- a status changed (done vs. planned, decided vs. proposed, open vs. resolved)
- a negation or condition was lost or added

Style differences are not problems.

# Output

- `problems`: one entry per problem (empty if none)
  - `id`: the item id
  - `kind`: `name`, `number`, `status`, or `negation`
  - `note`: one sentence
