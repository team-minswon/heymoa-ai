"""출발 종류별 관계 질문을 모델이 읽는 지시와 입력으로 렌더합니다.

지시(system)는 출발 종류가 같으면 늘 같고, 입력(user)만 cycle마다 바뀝니다. 캐시 prefix를
출발 종류별로 고정하려는 것입니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.candidates import RelationQuestion
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "KIND_LABELS",
    "RelationPromptInput",
    "render_relation_input",
    "render_relation_instructions",
]

KIND_LABELS: Mapping[ProposalKind, str] = {
    ProposalKind.AGENDA: "안건",
    ProposalKind.DECISION: "결정",
    ProposalKind.ACTION_ITEM: "할 일",
    ProposalKind.ISSUE: "이슈",
    ProposalKind.QUESTION: "질문",
    ProposalKind.STATUS_REPORT: "현황",
    ProposalKind.INSIGHT: "인사이트",
}


@dataclass(frozen=True, slots=True)
class RelationPromptInput:
    kind: ProposalKind
    content: str
    utterance: str
    context: Sequence[str] = ()


def render_relation_instructions(kind: ProposalKind, questions: Sequence[RelationQuestion]) -> str:
    """질문 목록만으로 만듭니다. 후보 수가 달라도 같은 출발 종류면 같은 문장입니다."""
    lines = [
        f"회의에서 방금 확정된 새 명제({KIND_LABELS[kind]})가 기존 명제와 어떻게 이어지는지 아래 질문에 각각 답합니다.",
        "질문마다 해당 후보 번호를 고르고, 해당하는 후보가 없으면 빈 배열로 답합니다. 관계 없음은 정상 결과입니다.",
        "후보는 질문마다 따로 번호가 붙습니다. 그 질문의 후보 번호만 씁니다.",
        "",
    ]
    for index, question in enumerate(questions, start=1):
        rule = question.rule
        lines += [
            f"{index}. {rule.field}: {rule.question}",
            f"   성립: {rule.holds}",
            f"   불성립: {rule.not_holds}",
        ]
    return "\n".join(lines)


def render_relation_input(
    source: RelationPromptInput,
    questions: Sequence[RelationQuestion],
    contents: Mapping[str, str],
    policy: RelationPolicy,
) -> str:
    rows = [f"새 {KIND_LABELS[source.kind]}: {source.content}", f"근거 발화: {source.utterance}"]
    context = list(source.context)[-policy.context_lines :] if policy.context_lines else []
    if context:
        rows += ["앞 맥락:", *(f"  {line}" for line in context)]
    for question in questions:
        labels = "·".join(KIND_LABELS[kind] for kind in sorted(question.rule.targets))
        rows += ["", f"[{question.rule.field}] {labels} 후보"]
        if not question.candidates:
            rows.append("  (후보 없음)")
        rows += [
            f"  {number}. {contents[item]}"
            for number, item in enumerate(question.candidates, start=1)
        ]
    return "\n".join(rows)
