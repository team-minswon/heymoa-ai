# Task

Read the whole meeting transcript and list, as separate units, what someone who missed the meeting **must know** afterwards. Another person's meeting record will later be checked against this list to see whether it captured the meeting. Write the list as it stands **at the end of the meeting**.

# Input

`TRANSCRIPT`: the meeting transcript, one utterance per line as `<number> <utterance>`. Speakers are not given.

# Procedure

1. Read the transcript from start to end and divide it, in your head, into the topics the meeting covered.
2. For each topic, write a unit for each of the following that occurred. A topic does not need to reach a conclusion to yield an issue, a status report, or an insight.
   - `DECISION`: something the meeting adopted. Count it only when the transcript shows the adoption. A short "okay" counts as acceptance only when it answers a request to adopt that proposal.
   - `ACTION_ITEM`: a task someone explicitly took on or was given. Include the deadline if one was given.
   - `ISSUE`: a current problem or blocker in this meeting or this product. Numbers that point to what remains (backlog, delay, failure count) are issues.
   - `STATUS_REPORT`: confirmed progress or results. Numbers that point to what was achieved (completion, improvement, volume handled) are status reports.
   - `INSIGHT`: knowledge useful beyond this meeting: a cause, constraint, criterion, or lesson. A target, budget, price, or requirement that the meeting treats as fixed from outside (management, a client) is an insight; it is a decision only if this meeting adopts it.
3. Do not write units for: greetings, meeting logistics, agenda announcements, backchannels ("yeah", "right"), repetitions, proposals nobody adopted, risks that have not happened, unverified assumptions or possibilities, and disagreement on its own.
4. Split units so that each one can be true, completed, or changed on its own. Two tasks are two units even when one person owns both; one task shared by two people is one unit. Keep the owner, deadline, condition, and scope inside the unit they belong to. If two utterances state the same fact, write one unit.
5. Write each unit as one sentence that can be understood on its own, in the language the meeting was held in.
   - If the transcript names who took or was given a task, by name or by role, write that owner. If the commitment is clear but the person cannot be identified, leave the owner out rather than writing "a team member". Do not guess identities from neighbouring lines.
   - Keep what each number measures (selling price, production cost, profit target) and its unit.
   - Do not invent a subject such as "the speaker" for a first-person utterance; leave the subject out instead.
6. Write each unit in its end-of-meeting form. If a value changed during the meeting (Friday → Monday), write the final value. When an issue is resolved or a task is completed in the meeting, keep its kind and say so in the same unit; do not add a second unit for the change.
7. Set `final_state`:
   - `withdrawn`: a decision that the meeting adopted and later explicitly revoked ("let's drop it", "cancel that") without adopting it again.
   - `standing`: everything else. Disagreement, postponing, and putting on hold are not withdrawal; resolved issues and completed tasks are standing.
8. Set `weight`:
   - `core`: every `DECISION`, `ACTION_ITEM`, and `ISSUE`, and any `STATUS_REPORT` or `INSIGHT` that a decision or task of this meeting depends on.
   - `supporting`: every other unit.
9. List the transcript line numbers the unit rests on in `lines`, at least one.

# Output

- `units`: in the order they came up in the meeting.
  - `text`: one sentence
  - `kind`: one of the five kinds above
  - `weight`: `core` or `supporting`
  - `final_state`: `standing` or `withdrawn`
  - `lines`: supporting line numbers
