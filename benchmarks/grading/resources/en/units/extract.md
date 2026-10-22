# Task

Read the whole meeting transcript and list, as separate units, what someone who missed the meeting **must know** afterwards. Another person's meeting record will later be checked against this list to see whether it captured the meeting. Write the list as it stands **at the end of the meeting**.

# Input

`TRANSCRIPT`: the meeting transcript, one utterance per line as `<number> <utterance>`. Speakers are not given.

# Procedure

1. Read the transcript from start to end and divide it, in your head, into the topics the meeting covered.
2. For each topic, write a unit for each of the following that occurred. Each kind matches how a live meeting note classifies items:
   - `DECISION`: something the meeting decided. A proposal counts only if someone accepted it.
   - `ACTION_ITEM`: someone will do something. Someone must take it on or be assigned it. Include the deadline if one was given.
   - `ISSUE`: a current problem or blocker in this meeting or this product. Numbers that point to what remains (backlog, delay, failure count) are issues.
   - `STATUS_REPORT`: confirmed progress or results. Numbers that point to what was achieved (completion, improvement, volume handled) are status reports.
   - `INSIGHT`: knowledge useful beyond this meeting: a cause, constraint, criterion, or lesson.
3. Do not write units for: greetings, meeting logistics, agenda announcements, backchannels ("yeah", "right"), talk that reached no conclusion, repetitions, proposals nobody accepted, risks that have not happened, unverified assumptions or possibilities, and disagreement on its own.
4. A unit is one sentence that can be understood on its own. Do not put two pieces of content in one sentence. Keep names of people that appear in the transcript. Do not invent a subject such as "the speaker" when the utterance is in the first person; leave the subject out instead.
5. Write each unit in its end-of-meeting form. If a value changed during the meeting (Friday → Monday), write the final value. If an issue was resolved or an action item was completed, say so in the sentence.
6. Set `final_state`:
   - `withdrawn`: the meeting explicitly took the decision back ("let's drop it", "cancel that"). Disagreement, postponing, or putting on hold is not withdrawal.
   - `standing`: everything else, including resolved issues and completed action items.
7. Set `weight`:
   - `core`: missing it would make someone misunderstand the meeting. Decisions, action items, and issues are usually core.
   - `supporting`: good to know, but the meeting still makes sense without it.
8. List the transcript line numbers the unit rests on in `lines`, at least one.

# Output

- `units`: in the order they came up in the meeting.
  - `text`: one sentence
  - `kind`: one of the five kinds above
  - `weight`: `core` or `supporting`
  - `final_state`: `standing` or `withdrawn`
  - `lines`: supporting line numbers
