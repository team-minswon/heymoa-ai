from pydantic import BaseModel, ConfigDict, Field

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["JudgementPolicy", "KindCriteria"]


class KindCriteria(BaseModel):
    """한 종류의 새 명제를 판정자에게 물을 때 쓰는 이름과 기준 문장 둘입니다."""

    model_config = ConfigDict(frozen=True)

    label: str
    """물음 문장의 `{label}` 자리에 들어가는, 그 종류를 풀어 쓴 말입니다."""
    holds: str
    not_holds: str


class JudgementPolicy(BaseModel):
    """새 명제를 판정자(Jev)로 거르는 값입니다. 켜고 끄는 것은 `policies.live.judge_enabled` 입니다."""

    model_config = ConfigDict(frozen=True)

    screened_kinds: frozenset[ProposalKind] | None = None
    """답변 규칙을 걸 새 명제의 종류입니다. 비어 있으면(`None`) 모든 종류에 겁니다. 판정자가 물을
    종류는 이 값이 아니라 `criteria` 가 정합니다. 실제 회의에서 결정·할 일이 거름에 많이 빠져서,
    그 종류를 빼고 재는 조건을 둡니다."""
    answer_rule: bool = True
    """물음 바로 뒤의 대답을 옮긴 새 명제를 버리는 규칙입니다. 재생에서 도입 전후를 가를 때만 끕니다."""
    model: str
    drop_below: float = Field(ge=0, le=1)
    """이 점수 아래의 새 명제를 버립니다. 실험의 버림 문턱이고, 사람 판정이 쌓이면 다시 맞춥니다."""

    max_questions_per_call: int = Field(gt=0)
    """한 호출에 싣는 물음 수입니다. 넘으면 뒤의 물음을 싣지 않고 그 명제는 통과로 둡니다."""

    instruction: str
    """새 명제마다 묻는 문장입니다. `{evidence}`·`{label}`·`{content}` 자리를 채웁니다."""

    criteria: dict[ProposalKind, KindCriteria]
    """종류마다 기준이 다릅니다. 한 문장으로 다섯 종류를 물으면 결정·할 일을 못 가렸습니다
    (APP-736 재생, 실제 회의 AUC 0.69 → 0.90). 여기 없는 종류는 묻지 않고 통과시킵니다."""
