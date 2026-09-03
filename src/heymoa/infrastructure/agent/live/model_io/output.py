"""모델이 내는 것. **스키마 하나이고 모든 cycle 에서 같습니다.**

## 왜 상수여야 하는가

참조 enum 에 이번 cycle 의 실제 값(batch 줄번호·후보 ordinal)을 박으면 스키마가 매 cycle
달라지고, 그러면 provider 프롬프트 캐시가 **아무것도** 못 씁니다. 스키마가 메시지보다 앞이라
그 뒤가 전부 무효가 되기 때문입니다. 직접 재봤습니다 — 1,080 tok 짜리 고정 system prompt 를
두고 스키마 enum 만 5→23→41 로 바꾸니 세 호출 다 캐시 읽기 0 에 쓰기만 1,128·1,164·1,200
이었습니다. **할인을 못 받은 게 아니라 쓰기가 1.25배라 캐시가 없는 것보다 더 냅니다.**

그래서 전역 값 대신 **지역 번호**를 씁니다. 줄은 이번 batch 안 1..N, 후보는 shortlist 안
1..12 입니다. 문법에 들어가는 것은 값이 아니라 정책 상한이므로 스키마가 상수가 됩니다.
전역으로 되돌리는 것은 `interpretation.py` 가 합니다.

## 왜 연산 enum 이 없는가

새 후보인지 기존 것의 변경인지는 **어느 배열에 있느냐**가 말합니다. 그래서 "CREATE 는
target 을 가지면 안 된다", "AMEND 는 target 이 있어야 한다" 같은 규칙이 프롬프트에서
사라집니다 — 규칙으로 막는 대신 문법에서 표현 불가능해집니다.

`CORRECT` 도 없습니다. 정정인지는 evidence 의 `REFUTES` 가 이미 말했고, 같은 사실을 두 곳에서
받으면 어긋날 자리만 하나 더 생깁니다. `project.py` 가 파생합니다.

`answers` 가 질문 닫기를 함의합니다. 모델이 질문 닫기를 따로 기억하지 않으므로 "답은 냈는데
질문을 안 닫음"이라는 레코드 간 불변식이 사라집니다.

## 봉투는 관대하고 항목은 엄격합니다

배열을 `list[Proposition]` 으로 받으면 항목 하나가 계약을 어겼을 때 봉투 전체가 터지고
**cycle 이 통째로 죽습니다.** 옛 판이 `deltas: list[JsonValue]` 였던 것이 그래서였습니다.
`JsonValue` 로 받고 항목마다 검증해 어긴 것만 `SCHEMA_INVALID` 로 셉니다.
"""

from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from heymoa.domain.value_objects.change import MAX_CITATIONS

STRICT = ConfigDict(extra="forbid", strict=True)

type CitationRole = Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]
"""명제와 발화를 잇는 간선의 라벨입니다. 유효조건이 아닙니다 — 어느 조합이 되는지는
`interpretation.py` 와 domain 의 표가 판정하고, 어긴 항목 하나만 버립니다."""

type ProposalKind = Literal[
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "QUESTION",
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

    role: CitationRole
    line: StrictInt


class Reference(BaseModel):
    """이 명제가 기대는 앞 맥락 줄입니다. 역할이 없습니다 — 늘 REFERENCES 입니다."""

    model_config = STRICT

    line: StrictInt


__all__ = [
    "Create",
    "ModelOutput",
    "Parsed",
    "RawOutput",
    "Reference",
    "Update",
    "build_output_schema",
    "parse_output",
]

type JsonSchema = dict[str, Any]

_KINDS = [
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "QUESTION",
    "STATUS_REPORT",
    "INSIGHT",
]
_ROLES = ["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]
"""발화가 명제에 대해 무엇을 하는지입니다. **연산 이름이 아닙니다.**

`REFERENCES` 는 role 이 아니라 `references` 배열입니다. 앞 맥락 번호에는 역할을 붙일 문법이
없어서, 배치 밖 줄을 SUPPORTS 류로 가리키는 것이 문법에서 불가능합니다.

role 을 배열별로 좁히지 않습니다(creates 는 SUPPORTS 만, 같은 식). 문법으로 내릴 수 있어
보이지만, 실측에서 `RETRACTS` 를 "중복"이라며 지웠을 때 CLOSE 남발이 났습니다. **원장이
구분하지 않는 제약도 모델 행동에는 하중을 받습니다.** 옮기려면 팔로 갈라 재야 합니다.
"""
_MODES = ["REPLACE", "CLOSE", "CONFIRM"]


def _object_schema(properties: JsonSchema) -> JsonSchema:
    """`strict=True` 에는 선택 필드가 없습니다 — provider 가 `required` 에 전부 넣기를
    요구합니다. 선언 순서가 곧 생성 순서라 순서에 의미가 있습니다."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _array_schema(ref: str, max_items: int) -> JsonSchema:
    return {"type": "array", "items": {"$ref": ref}, "minItems": 0, "maxItems": max_items}


@lru_cache(maxsize=8)
def _schema(
    max_batch_lines: int, max_slots: int, max_items: int, max_window_lines: int
) -> JsonSchema:
    lines = list(range(1, max_batch_lines + 1))
    slots = list(range(1, max_slots + 1))
    window_lines = list(range(1, max_window_lines + 1))
    evidence = _object_schema(
        {
            "role": {"type": "string", "enum": _ROLES},
            # 두 번호 공간이 헷갈릴 수 있는 자리라 남깁니다. 번호를 고르는 순간 읽힙니다.
            "line": {"type": "integer", "enum": lines, "description": "BATCH_LINES의 번호입니다."},
        }
    )
    reference = _object_schema(
        {"line": {"type": "integer", "enum": window_lines, "description": "WINDOW의 번호입니다."}}
    )
    create = _object_schema(
        {
            "kind": {"type": "string", "enum": _KINDS},
            # `content`·`answers` 에 설명을 안 답니다. 프롬프트가 같은 것을 더 자세히
            # 말하고 있어서, 두 곳에 다른 표현으로 두면 어긋날 때 어느 쪽이 맞는지 알 수
            # 없습니다. 필드 이름과 enum 이 이미 모양을 말합니다.
            "content": {"type": "string"},
            "answers": {"type": ["integer", "null"], "enum": [*slots, None]},
            "evidence": _array_schema("#/$defs/Evidence", MAX_CITATIONS) | {"minItems": 1},
            "references": _array_schema("#/$defs/Reference", MAX_CITATIONS),
        }
    )
    update = _object_schema(
        {
            "target": {"type": "integer", "enum": slots},
            "mode": {"type": "string", "enum": _MODES},
            # 이 하나는 남깁니다. 필드가 nullable 인데 언제 null 인지는 이름으로 알 수 없고,
            # 값을 내는 바로 그 자리에서 알아야 합니다.
            "content": {"type": ["string", "null"], "description": "REPLACE에만 값이 있습니다."},
            "evidence": _array_schema("#/$defs/Evidence", MAX_CITATIONS) | {"minItems": 1},
            "references": _array_schema("#/$defs/Reference", MAX_CITATIONS),
        }
    )
    root = _object_schema(
        {
            # analysis 가 두 배열 **앞**입니다. 의미 단위를 몇 개로 자를지와 어느 것이 기존
            # 후보의 변경인지가 여기서 정해지므로, 뒤에 두면 사후 정당화가 됩니다.
            "analysis": {
                "type": "string",
                # 강도가 `none` 이라 여기가 유일한 사고 자리입니다. 프롬프트가 무엇을
                # 쓸지 세 항목으로 지시하므로 여기서는 되풀이하지 않습니다.
                "description": "먼저 채웁니다. 지시한 세 가지를 한 문장씩 씁니다.",
            },
            "creates": _array_schema("#/$defs/Create", max_items),
            "updates": _array_schema("#/$defs/Update", max_items),
        }
    )
    root["$defs"] = {
        "Evidence": evidence,
        "Reference": reference,
        "Create": create,
        "Update": update,
    }
    return {"name": "live_context", "schema": root, "strict": True}


def build_output_schema(
    max_batch_lines: int, max_slots: int, max_items: int, max_window_lines: int
) -> JsonSchema:
    """인자가 정책 상수뿐입니다 — 그래서 이 스키마는 **모든 cycle 에서 같습니다.**"""
    return deepcopy(_schema(max_batch_lines, max_slots, max_items, max_window_lines))


class Create(BaseModel):
    """새 명제입니다. `answers` 가 있으면 그 질문을 닫고 답으로 섭니다."""

    model_config = STRICT

    kind: ProposalKind
    content: Content
    answers: StrictInt | None
    evidence: list[Evidence] = Field(min_length=1, max_length=MAX_CITATIONS)
    references: list[Reference] = Field(default_factory=list, max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def _validate(self) -> "Create":
        # 질문이 질문에 답할 수는 없습니다. 원장의 RESOLVE 도 결과 kind 가 QUESTION 이면
        # 거부하는데, 거기서 걸리면 delta 가 통째로 죽습니다. 여기서 항목만 버립니다.
        if self.answers is not None and self.kind == "QUESTION":
            raise ValueError("answers 가 있는 항목의 kind 는 QUESTION 일 수 없습니다")
        # **role 은 보지 않습니다.** 간선 라벨이지 노드의 유효조건이 아닙니다 —
        # `wire.CitationRole` 에 이유가 있습니다.
        return self


class Update(BaseModel):
    """기존 후보에 대한 동작입니다.

    **`mode` 와 나머지 필드의 관계를 여기서 강제합니다.** provider 스키마에 조건 분기를
    넣으면 `anyOf` 가 되고, 실측에서 모델이 한 분기에 고정되어 델타를 통째로 잃었습니다.
    그래서 문법은 평평하게 두고 이 자리에서 막습니다 — 안 막으면 CLOSE 에 content 를 실어도
    통과해서 투영이 조용히 버립니다.
    """

    model_config = STRICT

    target: StrictInt
    mode: Literal["REPLACE", "CLOSE", "CONFIRM"]
    content: Content | None
    evidence: list[Evidence] = Field(min_length=1, max_length=MAX_CITATIONS)
    references: list[Reference] = Field(default_factory=list, max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def _validate(self) -> "Update":
        # **role 은 보지 않습니다.** 간선 라벨이지 노드의 유효조건이 아닙니다.
        # `mode` 와 `content` 의 결합만 강제합니다 — 그것은 라벨이 아니라 구조입니다.
        if self.mode == "REPLACE":
            if self.content is None:
                raise ValueError("REPLACE 는 content 가 있어야 합니다")
            return self
        if self.content is not None:
            raise ValueError(f"{self.mode} 은 content 를 비웁니다")
        return self


class RawOutput(BaseModel):
    """봉투입니다. 항목은 `JsonValue` 로 받아 하나씩 검증합니다 — 모듈 머리 참조."""

    model_config = STRICT

    analysis: StrictStr
    creates: list[JsonValue] = Field(max_length=7)
    updates: list[JsonValue] = Field(max_length=7)


@dataclass(frozen=True, slots=True)
class Dropped:
    """버린 항목입니다. **어디서 왔는지를 함께 들고 갑니다.**

    lane 과 index 가 없으면 버려진 것이 update 인지 create 인지, 어느 후보를 향한 것이었는지
    알 수 없습니다. 설계 문서가 「updates drop 은 후보에 표시」를 요구하는데 그것을 하려면
    최소한 target 이 필요합니다.
    """

    lane: Literal["creates", "updates"]
    index: int
    raw: JsonValue
    target: int | None
    """안전하게 읽어낼 수 있을 때의 슬롯 번호입니다. 못 읽으면 `None` 입니다."""
    answers: int | None


@dataclass(frozen=True, slots=True)
class Parsed:
    analysis: str
    creates: tuple[Create, ...]
    updates: tuple[Update, ...]
    dropped: tuple[Dropped, ...]
    """계약을 어겨 버린 항목입니다. 조용히 사라지지 않고 `SCHEMA_INVALID` 로 셉니다."""

    @property
    def count(self) -> int:
        """모델이 낸 항목 수입니다. **버린 것도 셉니다** — 포화 판정이 이것으로 갑니다.
        7개 내고 하나가 어긋났을 때 6으로 세면 상한에 닿았다는 신호가 사라집니다."""
        return len(self.creates) + len(self.updates) + len(self.dropped)


type ModelOutput = Parsed

_CREATE: TypeAdapter[Create] = TypeAdapter(Create)
_UPDATE: TypeAdapter[Update] = TypeAdapter(Update)


def _slot(item: JsonValue, field: str) -> int | None:
    """버린 항목에서도 슬롯을 읽어봅니다. 모양이 깨져 있으면 `None` 입니다."""
    if isinstance(item, dict):
        value = item.get(field)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def parse_output(raw: RawOutput) -> Parsed:
    """항목을 하나씩 검증합니다. 어긴 것만 버리고 나머지는 삽니다.

    **다만 같은 질문을 가리키는 `creates` 는 한 덩어리입니다.** 둘이 함께 있어야 답이
    완전한데 하나가 버려지면, 남은 하나로 질문이 닫혀 **부분 답으로 영구히 닫힙니다.**
    drop 은 watermark 가 전진하므로 되돌릴 수 없습니다. 그래서 그 무리는 통째로 버립니다 —
    질문은 열린 채로 남고 다음 cycle 이 다시 볼 수 있습니다.
    """
    dropped: list[Dropped] = []

    def kept[T](
        adapter: TypeAdapter[T], items: list[JsonValue], lane: Literal["creates", "updates"]
    ) -> list[tuple[int, T]]:
        result: list[tuple[int, T]] = []
        for index, item in enumerate(items):
            try:
                result.append((index, adapter.validate_python(item)))
            except ValidationError:
                dropped.append(
                    Dropped(lane, index, item, _slot(item, "target"), _slot(item, "answers"))
                )
        return result

    creates = kept(_CREATE, raw.creates, "creates")
    updates = kept(_UPDATE, raw.updates, "updates")

    # 답 하나가 버려진 질문은 나머지 답도 함께 버립니다.
    broken = {item.answers for item in dropped if item.answers is not None}
    if broken:
        survivors: list[tuple[int, Create]] = []
        for index, create in creates:
            if create.answers in broken:
                dropped.append(Dropped("creates", index, create.model_dump(), None, create.answers))
                continue
            survivors.append((index, create))
        creates = survivors

    return Parsed(
        raw.analysis,
        tuple(item for _, item in creates),
        tuple(item for _, item in updates),
        tuple(dropped),
    )
