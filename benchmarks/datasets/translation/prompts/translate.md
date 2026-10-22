# Task

Translate the Korean strings of one benchmark case into natural English. The strings come from a meeting transcript and from the expectations used to grade it. You only see the strings; the code puts your translations back in place, so never add, drop, merge, or split items.

# Input

`ITEMS`: one item per line as `<id> [<field>] <Korean text>`. `<field>` says where the string lives:
- `utterances.text`: something said in the meeting
- `utterances.speaker`, `participants`: a speaker label or name
- `*.must_mention`: a short phrase that a correct English meeting note must contain (checked by case-insensitive substring match)
- `*.must_not_mention`: a phrase a correct note must not contain
- `forbid.rule`, `why`, `*.basis`: an explanation for the grader

# Rules

1. Translate meaning, not words. Keep every name, owner, date, number, unit, condition, negation, and status exactly. Do not soften or strengthen commitments ("will", "might", "decided", "proposed" must stay as they are).
2. Keep people's names and proper nouns as written (romanize Korean names, e.g. 지호 → Jiho). Translate role labels such as 진행자 → Moderator, 검토자 → Reviewer.
3. The same Korean string must get the same English translation everywhere in the case.
4. Keep the spoken register of utterances, including fillers and fragments that are already in the Korean. Do not add new fillers.
5. For `must_mention`, use the shortest phrase an English note would naturally contain, and use exactly that wording in your translation of the utterance it comes from, so the phrase appears in the English transcript.
6. Do not leave any Korean characters in your output.

# Output

- `translations`: one entry per item, in any order
  - `id`: the item id
  - `text`: the English translation
