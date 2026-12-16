from pydantic import BaseModel, ConfigDict, Field

from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["JudgementPolicy", "KindCriteria"]


class KindCriteria(BaseModel):
    """한 종류의 새 명제를 판정자에게 물을 때 쓰는 이름과 기준 문장 둘입니다."""

    model_config = ConfigDict(frozen=True)

    label: str
    """물음 문장의 `{label}` 자리에 들어가는, 그 종류를 풀어 쓴 말입니다."""
    holds: str
    not_holds: str


class JudgementPolicy(BaseModel):
    """새 명제를 판정자(Jev)로 거르는 값입니다."""

    model_config = ConfigDict(frozen=True)

    screened_kinds: frozenset[ProposalKind] | None = None
    """답변 규칙을 걸 새 명제의 종류입니다. `None` 이면 모든 종류에 겁니다."""
    answer_rule: bool = True
    """물음 바로 뒤의 대답을 옮긴 새 명제를 버릴지 정합니다."""
    model: str
    drop_below: float = Field(ge=0, le=1)
    """이 점수 아래의 새 명제를 버립니다."""

    max_questions_per_call: int = Field(gt=0)
    """한 호출에 싣는 물음 수입니다. 넘으면 뒤의 물음은 싣지 않고 그 명제를 통과시킵니다."""

    instruction: str
    """새 명제마다 묻는 문장입니다. `{evidence}`·`{label}`·`{content}` 자리를 채웁니다."""

    criteria: dict[ProposalKind, KindCriteria]
    """종류별 판정 기준입니다. 여기 없는 종류는 묻지 않고 통과시킵니다."""
