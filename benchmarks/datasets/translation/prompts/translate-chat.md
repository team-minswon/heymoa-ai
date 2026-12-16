# Task

Translate the Korean strings of one chat benchmark case into natural English. A case is a user's conversation with a meeting assistant: the meeting notes and search results the assistant can read, the user's questions, and the expectations used to grade the answers. You only see the strings; the code puts your translations back in place, so never add, drop, merge, or split items.

# Input

`ITEMS`: one item per line as `<id> [<field>] <Korean text>`. Each item is one line of text. `<field>` says where the string lives:
- `note_bodies.transcript`, `note.transcript`, `search_hits.text`: a line said in a meeting, usually `<speaker>: <utterance>`
- `title`, `summary`, `content`, `items.*`, `revisions.*`, `knowledge.*`, `proposal_changes.*`: meeting notes, summaries, proposals, and approved project knowledge
- `external.*`: a response from an outside tool such as Linear or GitHub
- `external.match`: a string the assistant's request to that tool must contain
- `turns.user`: a question the user asks the assistant
- `must_mention`: a short phrase a correct English answer must contain (checked by case-insensitive substring match)
- `must_not_mention`: a phrase a correct answer must not contain
- `must_not_match`: a Python regular expression a correct answer must not match
- `tool_args`, `args`: a keyword the assistant must put into a tool call, or an exact argument value
- `name`, `why`, `rule`, `basis`: an explanation for the grader

# Rules

1. Translate meaning, not words. Keep every name, owner, date, number, unit, condition, negation, and status exactly. Do not soften or strengthen commitments ("will", "might", "decided", "proposed" must stay as they are).
2. Keep people's names and proper nouns as written (romanize Korean names, e.g. 지호 → Jiho). Translate role labels such as 진행자 → Moderator, 검토자 → Reviewer. Keep identifiers, issue keys, and code as they are.
3. The same Korean term must get the same English translation everywhere in the case, so that a phrase in a question, a meeting line, and an expectation still match.
4. Keep the spoken register of meeting lines, including fillers and fragments that are already in the Korean. Do not add new fillers. Keep the `<speaker>: ` prefix format.
5. Write questions the way an English-speaking user would ask them, keeping what they ask for and any scope they name ("this meeting", "other meetings", "this project").
6. For `must_mention`, use the shortest phrase an English answer would naturally contain, and use exactly that wording where the same fact appears in the meeting lines or notes. When a `must_mention` lists spelling variants of one value (such as `11월 26일`, `11/26`), give English variants an answer could use.
7. For `must_not_match`, write a Python regular expression that catches the same wrong English answers. Keep the structure and the number boundaries such as `(?<![\d,])`; replace only the Korean words and units (for example `원` → `won|KRW`, `일` after a number → `days?`).
8. For `tool_args` and `external.match`, use the English keyword the assistant would put in that call, matching your translation of the same term elsewhere.
9. Do not leave any Korean characters in your output.

# Output

- `translations`: one entry per item, in any order
  - `id`: the item id
  - `text`: the English translation
