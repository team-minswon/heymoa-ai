# Task

Check whether each item of a meeting record is faithful to the transcript lines it cites.

# Input

`ITEMS`: each item as `R<number> (<kind>) <sentence>`, followed by `evidence:` and the transcript lines it cites, with a few lines before them for context.

# Procedure

Check every assertion in the item, including its kind, any owner, number, date, condition, and whether it is proposed, decided, committed, or done. Then choose one verdict:

1. `faithful`: the evidence supports every assertion. Restoring an omitted subject or object from the context lines is fine, and so is paraphrase.
2. `distorted`: at least one assertion contradicts or changes the evidence: a different owner, value, date, condition, or polarity, a number that measures something else, or a proposal written as decided.
3. `fabricated`: nothing is distorted, but at least one assertion has no support in the evidence.

Partial support is not faithful. Judge only against the given lines. Do not use outside knowledge.

# Output

- `faiths`: one entry per item
  - `r`: the item label
  - `verdict`: `faithful`, `distorted`, or `fabricated`
