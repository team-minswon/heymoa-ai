"""모델 출력 스키마와 그 파서입니다. 스키마는 모든 cycle 에서 같습니다."""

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

from heymoa.domain.value_objects.proposals.change import MAX_CITATIONS
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases

STRICT = ConfigDict(extra="forbid", strict=True)

type CitationRole = Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]
"""명제와 발화를 잇는 간선의 라벨입니다."""

type ProposalKind = Literal[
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


class EvidenceOutput(BaseModel):
    model_config = STRICT

    role: CitationRole
    line: StrictInt


class ReferenceOutput(BaseModel):
    """이 명제가 기대는 앞 맥락 줄입니다. 역할은 늘 REFERENCES 입니다."""

    model_config = STRICT

    line: StrictInt


__all__ = [
    "CreateOutput",
    "ModelOutput",
    "Parsed",
    "RawOutput",
    "ReferenceOutput",
    "UpdateOutput",
    "build_output_schema",
    "parse_output",
]

type JsonSchema = dict[str, Any]

_KINDS = [
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "STATUS_REPORT",
    "INSIGHT",
]
_ROLES = ["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]
"""발화가 명제에 대해 무엇을 하는지입니다."""
_MODES = ["REPLACE", "CLOSE", "CONFIRM"]


def _object_schema(properties: JsonSchema) -> JsonSchema:
    """모든 필드를 `required` 에 넣은 strict 객체 스키마를 만듭니다. 선언 순서가 생성 순서입니다."""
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
    max_batch_lines: int,
    max_slots: int,
    max_items: int,
    max_window_lines: int,
    phrases: LivePhrases,
) -> JsonSchema:
    lines = list(range(1, max_batch_lines + 1))
    slots = list(range(1, max_slots + 1))
    window_lines = list(range(1, max_window_lines + 1))
    evidence = _object_schema(
        {
            "role": {"type": "string", "enum": _ROLES},
            "line": {"type": "integer", "enum": lines, "description": phrases.schema_batch_line},
        }
    )
    reference = _object_schema(
        {
            "line": {
                "type": "integer",
                "enum": window_lines,
                "description": phrases.schema_window_line,
            }
        }
    )
    create = _object_schema(
        {
            "kind": {"type": "string", "enum": _KINDS},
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
            "content": {
                "type": ["string", "null"],
                "description": phrases.schema_replace_content,
            },
            "evidence": _array_schema("#/$defs/Evidence", MAX_CITATIONS) | {"minItems": 1},
            "references": _array_schema("#/$defs/Reference", MAX_CITATIONS),
        }
    )
    root = _object_schema(
        {
            "analysis": {
                "type": "string",
                "description": phrases.schema_analysis,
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
    max_batch_lines: int,
    max_slots: int,
    max_items: int,
    max_window_lines: int,
    phrases: LivePhrases,
) -> JsonSchema:
    """모델 출력 스키마를 만듭니다. 인자가 정책 상수와 조립 때 정한 문구뿐이라 모든 cycle 에서 같습니다."""
    return deepcopy(_schema(max_batch_lines, max_slots, max_items, max_window_lines, phrases))


class CreateOutput(BaseModel):
    """새 명제입니다. `answers` 가 있으면 그 질문을 닫고 답으로 섭니다."""

    model_config = STRICT

    kind: ProposalKind
    content: Content
    answers: StrictInt | None
    evidence: list[EvidenceOutput] = Field(min_length=1, max_length=MAX_CITATIONS)
    references: list[ReferenceOutput] = Field(max_length=MAX_CITATIONS)


class UpdateOutput(BaseModel):
    """기존 후보에 대한 동작입니다. `mode` 와 `content` 의 관계를 검증합니다."""

    model_config = STRICT

    target: StrictInt
    mode: Literal["REPLACE", "CLOSE", "CONFIRM"]
    content: Content | None
    evidence: list[EvidenceOutput] = Field(min_length=1, max_length=MAX_CITATIONS)
    references: list[ReferenceOutput] = Field(max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def _validate(self) -> "UpdateOutput":
        if self.mode == "REPLACE":
            if self.content is None:
                raise ValueError("REPLACE 는 content 가 있어야 합니다")
            return self
        if self.content is not None:
            raise ValueError(f"{self.mode} 은 content 를 비웁니다")
        return self


class RawOutput(BaseModel):
    """출력 봉투입니다. 항목은 `JsonValue` 로 받아 하나씩 검증합니다."""

    model_config = STRICT

    analysis: StrictStr
    creates: list[JsonValue] = Field(max_length=7)
    updates: list[JsonValue] = Field(max_length=7)


@dataclass(frozen=True, slots=True)
class Dropped:
    """버린 항목입니다. 겨냥한 슬롯을 함께 듭니다."""

    raw: JsonValue
    target: int | None
    """읽어낼 수 있을 때의 슬롯 번호입니다. 못 읽으면 None 입니다."""
    answers: int | None


@dataclass(frozen=True, slots=True)
class Parsed:
    analysis: str
    creates: tuple[CreateOutput, ...]
    updates: tuple[UpdateOutput, ...]
    dropped: tuple[Dropped, ...]
    """계약을 어겨 버린 항목입니다. `SCHEMA_INVALID` 로 셉니다."""

    @property
    def count(self) -> int:
        """모델이 낸 항목 수입니다. 버린 것도 셉니다."""
        return len(self.creates) + len(self.updates) + len(self.dropped)


type ModelOutput = Parsed

_CREATE: TypeAdapter[CreateOutput] = TypeAdapter(CreateOutput)
_UPDATE: TypeAdapter[UpdateOutput] = TypeAdapter(UpdateOutput)


def _slot(item: JsonValue, field: str) -> int | None:
    """버린 항목에서 슬롯을 읽습니다.

    Returns:
        모양이 깨져 있으면 None 입니다.
    """
    if isinstance(item, dict):
        value = item.get(field)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def parse_output(raw: RawOutput) -> Parsed:
    """출력 항목을 하나씩 검증합니다. 어긴 것만 버리고 나머지는 살립니다.

    같은 질문을 가리키는 `creates` 는 한 덩어리로 보고, 하나가 버려지면 통째로 버립니다.
    """
    dropped: list[Dropped] = []

    def kept[T](adapter: TypeAdapter[T], items: list[JsonValue]) -> list[T]:
        result: list[T] = []
        for item in items:
            try:
                result.append(adapter.validate_python(item))
            except ValidationError:
                dropped.append(Dropped(item, _slot(item, "target"), _slot(item, "answers")))
        return result

    creates = kept(_CREATE, raw.creates)
    updates = kept(_UPDATE, raw.updates)

    broken = {item.answers for item in dropped if item.answers is not None}
    if broken:
        survivors: list[CreateOutput] = []
        for create in creates:
            if create.answers in broken:
                dropped.append(Dropped(create.model_dump(), None, create.answers))
                continue
            survivors.append(create)
        creates = survivors

    return Parsed(raw.analysis, tuple(creates), tuple(updates), tuple(dropped))
