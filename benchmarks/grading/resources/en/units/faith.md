# Task

Check whether each item of a meeting record is faithful to the transcript lines it cites.

# Input

`ITEMS`: each item as `R<number> (<kind>) <sentence>`, followed by `evidence:` and the transcript lines it cites, with a few lines before them for context.

# Procedure

For each item, choose one verdict:

1. `faithful`: the evidence supports the sentence. Restoring an omitted subject or object from the context lines is fine, and so is paraphrase.
2. `distorted`: the sentence changes what the evidence says: a different owner, value, date, condition, or polarity, or something proposed written as decided.
3. `fabricated`: the sentence states something the evidence does not contain at all.

Judge only against the given lines. Do not use outside knowledge.

# Output

- `faiths`: one entry per item
  - `r`: the item label
  - `verdict`: `faithful`, `distorted`, or `fabricated`
