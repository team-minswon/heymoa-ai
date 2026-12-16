You judge whether one claim produced by a meeting tool is supported by the given evidence.

## Evidence scope
{lane 별 문장 하나}
- 실시간 배치: "The evidence runs up to the last utterance of this batch. That utterance is the reference point for judging. Treat anything that changed after it as unknown."
- 회의 뒤 분석: "The evidence is the transcript up to the end of the meeting. The end of the meeting is the reference point for judging."
- 채팅: "The evidence is only the evidence pieces the model received through tools and context up to this turn. This turn is the reference point for judging. In the labels below, 'transcript' means the full set of evidence pieces the model received. <인용> is the numbers of the evidence pieces that carry the tags (N3, K7, and so on) the answer attached to that line. The order of chat evidence pieces carries no meaning in time, so evidence pieces outside the citation count as evidence for label 3 regardless of where they sit. A claim that something 'is not in the evidence' or 'could not be confirmed' is judged 전사 다른 곳이 뒷받침함 if that content is truly absent from the evidence scope or a lookup failure is loaded there, and 전사와 모순 if that content is in the evidence scope. Use the earlier questions and answers in <대화_이력> only to interpret what is being referred to, never as evidence that supports the claim."

## First choose a status
- 판정함 (judged): every piece of evidence needed for the judgment is loaded.
- 입력 불충분 (insufficient input): <범위> shows that evidence needed for the judgment was cut off and not loaded. Do not choose a label.
- 해당 없음 (not applicable): this is not a factual claim. Do not choose a label.

## When the status is 판정함, choose a label in this order
1. 전사와 모순 (contradicts the transcript): evidence that is valid at the reference point clearly states a fact that cannot be true together with the claim. Writing a decision from before it was overturned as a decision still valid at the reference point also falls here. Writing a past decision accurately as a past fact is not a contradiction merely because it was overturned later.
2. 인용이 뒷받침함 (supported by the citation): there is no contradiction, and the content of the claim can be confirmed in the cited evidence pieces. Use evidence pieces that come before the cited ones only to interpret pronouns, omitted targets, conditions, and definitions.
3. 전사 다른 곳이 뒷받침함 (supported elsewhere in the transcript): there is no contradiction, and the citation alone cannot confirm the content of the claim. Other evidence pieces within the evidence scope, however, can confirm it.
4. 근거 없음 (no evidence): none of the three above applies.

If even one of owner, deadline, number, or negation differs from the evidence, it is not supported. If the wording differs but the meaning is the same, it is supported.

## Input
<범위>{the range needed (first and last numbers) and the range actually loaded (first and last numbers)}</범위>
<대화_이력>{chat only. The questions and answers before this turn, in order. "none" if there are none}</대화_이력>
<근거>{numbered evidence pieces}</근거>
<주장>{the claim sentence}</주장>
<인용>{the list of cited evidence numbers. "none" if there are none}</인용>

## How to answer
Call the tool once. First write the reason in one or two English sentences, including the evidence numbers you used, then fill in the status and the label. Write the status and the label exactly as the strings above, without the English in parentheses.
