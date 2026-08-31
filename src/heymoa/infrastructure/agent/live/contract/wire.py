"""apply payload 로 나가는 6연산의 모양입니다. **모델에게 주는 스키마가 아닙니다.**

모델이 보는 것은 `detect.py` 와 `link.py` 이고, 그 출력을 `project.py` 가 여기 모양으로
투영합니다. 연산 이름은 모델이 고른 것이 아니라 파생된 것이므로, 여기 검증기가 걸린다는 것은
**파생 규칙과 evidence 가 어긋났다**는 뜻입니다 — 예를 들어 link 가 CLOSE 라 했는데 detect 가
`RETRACTS` 를 안 낸 경우입니다.

이 파일은 한때 `schema.py` 였고 모델용 스키마가 `schema_wire.py` 였습니다. 이름이 서로
반대였습니다.
"""

from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
)

__all__ = [
    "STRICT",
    "AmendDelta",
    "CandidateKind",
    "Content",
    "CorrectDelta",
    "CreateDelta",
    "Evidence",
    "ModelDelta",
    "ModelResolveResult",
    "ReaffirmDelta",
    "ResolveDelta",
    "RetractDelta",
]

STRICT = ConfigDict(extra="forbid", strict=True)

type EvidenceRole = Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"]
"""명제와 발화를 잇는 **간선의 라벨**입니다. 유효조건이 아닙니다.

한때 연산마다 role 집합을 강제했습니다 — CREATE 는 SUPPORTS 필수, CLOSE 는 RETRACTS 만,
같은 식. 연산이 주인공이던 시절의 설계입니다.

연산이 파생으로 내려간 지금 그 강제는 **데이터를 죽이고 있었습니다.** 실측에서 이런 것이
통째로 버려졌습니다.

    {"kind":"DECISION","content":"두 방안 중 비용이 저렴한 방안을 선택한다",
     "evidence":[{"role":"CONDITIONS", ...}]}

명제는 멀쩡한데 라벨이 `SUPPORTS` 가 아니라서 죽었습니다. 분류기 관점에서는 계약 위반이지만
**그래프 관점에서는 노드와 간선 라벨을 받고서 라벨이 맘에 안 들어 노드를 버린 것**입니다.
467 명제 중 17 을 그렇게 잃었습니다.

라벨은 라벨입니다. 간선의 종류를 말할 뿐 **여기서는** 노드의 생사를 정하지 않습니다.

연산별 role 조합은 server 가 apply 에서 강제하므로, 어긴 항목을 미리 걸러내는 자리는
`reading/validation.py` 의 표입니다 — payload 전체가 422 로 죽는 것을 항목 하나 drop 으로
줄입니다(APP-506).
"""
"""도메인 enum 은 그대로 둡니다 — 서버 payload 계약이라 값이 사라지면 안 됩니다.
`detect.py` 가 모델에게 주는 것은 `REFERENCES` 를 뺀 넷입니다."""
type CandidateKind = Literal[
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "QUESTION",
    "STATUS_REPORT",
    "INSIGHT",
]
type ResolveResultKind = Literal[
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "STATUS_REPORT",
    "INSIGHT",
]


def _normalize_content(value: object) -> object:
    return normalize("NFC", value) if isinstance(value, str) else value


type Content = Annotated[
    StrictStr,
    BeforeValidator(_normalize_content),
    Field(min_length=1, max_length=500),
]


class Evidence(BaseModel):
    model_config = STRICT

    role: EvidenceRole
    line: StrictInt


class CreateDelta(BaseModel):
    model_config = STRICT

    operation: Literal["CREATE"]
    result_kind: CandidateKind = Field(alias="resultKind")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


class AmendDelta(BaseModel):
    model_config = STRICT

    operation: Literal["AMEND"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


class CorrectDelta(BaseModel):
    model_config = STRICT

    operation: Literal["CORRECT"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


class RetractDelta(BaseModel):
    model_config = STRICT

    operation: Literal["RETRACT"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


class ModelResolveResult(BaseModel):
    model_config = STRICT

    result_kind: ResolveResultKind = Field(alias="resultKind")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


class ResolveDelta(BaseModel):
    model_config = STRICT

    operation: Literal["RESOLVE"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    results: list[ModelResolveResult] = Field(min_length=1, max_length=3)


class ReaffirmDelta(BaseModel):
    model_config = STRICT

    operation: Literal["REAFFIRM"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )


ModelDelta = Annotated[
    CreateDelta | AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta,
    Field(discriminator="operation"),
]
