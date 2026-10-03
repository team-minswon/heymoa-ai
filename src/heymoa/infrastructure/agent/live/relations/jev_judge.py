"""`RelationJudge` 의 Jev 구현입니다. 관계 질문을 판정자의 예/아니오 물음으로 옮깁니다.

모델에게 보일 문장과 재료의 모양을 정하는 자리라 infrastructure 에 둡니다. LLM 호출이 아니라
cycle 호출 예산에 안 듭니다(09-28 결정).

도착 명제 하나마다 한 호출이고, 관계 × 후보마다 물음 하나입니다. 기준 문장은
`relations.yml` 의 `holds`·`not_holds`·`counter_example` 그대로입니다.
"""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.interfaces.live.judge import JudgeQuestion, PropositionJudge
from heymoa.application.interfaces.relations import RelationJudge, RelationJudgeError

__all__ = ["JevRelationJudge"]


class JevRelationJudge(RelationJudge):
    def __init__(self, judge: PropositionJudge, *, threshold: float) -> None:
        self._judge = judge
        self._threshold = threshold

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        questions = [
            JudgeQuestion(
                f"{question.relation}__{number}",
                f"새 명제가 후보 「{_candidate_key(question.relation, number)}」 에 대해 "
                f"{question.relation} 관계입니까? "
                f"{question.rule.question} ({question.rule.definition})",
                question.rule.holds,
                f"{question.rule.not_holds} {question.rule.counter_example}",
            )
            for question in query.questions
            for number, _ in enumerate(question.candidates, start=1)
        ]
        state: dict[str, JsonValue] = {
            "새 명제": f"[{query.kind.value}] {query.content}",
            "근거 발화": query.utterance,
            "앞 맥락": list(query.context),
            # 관계마다 1 부터 매기므로 번호만 쓰면 뒤 관계의 후보가 앞 관계의 후보를 덮습니다.
            "후보 명제": {
                _candidate_key(question.relation, number): query.contents[candidate]
                for question in query.questions
                for number, candidate in enumerate(question.candidates, start=1)
            },
        }
        try:
            scores = await self._judge.score(state, questions)
        except Exception as error:
            raise RelationJudgeError(type(error).__name__) from error
        return {
            question.relation: [
                number
                for _, number in sorted(
                    (
                        (score, number)
                        for number, _ in enumerate(question.candidates, start=1)
                        # 답이 빠진 후보는 관계 없음입니다.
                        for score in (scores.get(f"{question.relation}__{number}", 0.0),)
                        if score >= self._threshold
                    ),
                    reverse=True,
                )[: question.rule.max_targets]
            ]
            for question in query.questions
        }


def _candidate_key(relation: str, number: int) -> str:
    return f"{relation} {number}"
