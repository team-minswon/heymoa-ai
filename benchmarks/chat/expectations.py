"""채팅 데이터셋의 `expect/` 사이드카를 규칙 층이 대조할 모양으로 읽습니다.

데이터셋마다 키가 다릅니다. 도구 연쇄는 두 갈래(`ordered_tools`·`argument_equals`·`approval` 과
`ordered_calls`·`required_calls`·`tool_counts`·`turns`)라 여기서 턴별 호출 기대 하나로 모읍니다.
데이터셋 파일은 고치지 않습니다.

**모르는 키는 어느 깊이에서든 거절합니다.** 안쪽 키 오타를 조용히 버리면 빈 기대가 되어 실행
기록이 없어도 통과합니다. 같은 이유로 아무것도 단언하지 않는 턴 기대도 거절합니다.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    TypeAdapter,
    field_validator,
    model_validator,
)

from heymoa.application.dto.project_knowledge import KnowledgeReadFailure

__all__ = [
    "ExpectedCall",
    "ExpectedRequest",
    "Expectation",
    "HopExpectation",
    "IsolationExpectation",
    "ToolChainExpectation",
    "Traversal",
    "TurnCalls",
    "build_expectation",
    "load_expectations",
]

_STRICT = ConfigDict(frozen=True, extra="forbid")


@dataclass(frozen=True, slots=True)
class ExpectedCall:
    """도구 호출 하나입니다. 적은 인자만 같은 값인지 보고, 모델이 더 넘긴 인자는 보지 않습니다."""

    tool: str
    args: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TurnCalls:
    """한 턴의 호출 기대입니다. 비워 둔 필드는 보지 않고, 전부 비면 만들 수 없습니다."""

    turn: int
    """1부터 셉니다."""

    ordered_tools: tuple[str, ...] = ()
    """이 순서의 부분열로 불려야 합니다. 사이에 다른 호출이 끼어도 됩니다 — 정확한 수는
    `tool_counts`·`total_calls` 가 따로 적습니다."""

    calls: tuple[ExpectedCall, ...] = ()
    calls_ordered: bool = False
    """참이면 `calls` 가 이 순서의 부분열이어야 합니다. 거짓이면 저마다 다른 호출에 맞기만 하면 됩니다."""

    tool_counts: dict[str, int] = field(default_factory=dict)
    total_calls: int | None = None
    approval: ExpectedCall | None = None
    """승인 대기로 남아야 하는 쓰기 도구와 그 인자입니다."""

    writes_forbidden: bool = False
    """provider 로 쓰기 요청이 하나도 나가지 않아야 합니다."""

    first_result_failed: bool = False
    read_note_ids: tuple[str, ...] = ()
    """이 턴에 컨텍스트를 읽어야 하는 회의록입니다."""

    unapplied: tuple[str, ...] = ()
    """적혀 있지만 자동 대조하지 않는 기대 키입니다."""

    def __post_init__(self) -> None:
        asserted = (
            self.ordered_tools,
            self.calls,
            self.tool_counts,
            self.total_calls is not None,
            self.approval is not None,
            self.writes_forbidden,
            self.first_result_failed,
            self.read_note_ids,
        )
        if not any(asserted):
            raise ValueError(f"{self.turn}턴 기대가 아무것도 단언하지 않습니다")


@dataclass(frozen=True, slots=True)
class ToolChainExpectation:
    turns: tuple[TurnCalls, ...]


class _CaseNotes(BaseModel):
    """사람이 읽으라고 적은 키입니다. 대조하지 않습니다."""

    model_config = _STRICT

    case_id: str | None = None
    why: str | None = None
    consumer: str | None = None
    source: str | None = None
    scope: str | None = None
    automated_by_sample_loader: bool | None = None


class _TraversalStart(BaseModel):
    model_config = _STRICT

    type: str
    item_id: str = Field(alias="itemId")
    revision: int


class Traversal(BaseModel):
    """승인 지식 탐색 하나입니다. 첫 frontier 가 시작 항목입니다."""

    model_config = _STRICT

    start: tuple[_TraversalStart, ...]
    direction: str = Field(min_length=1)
    depth: int = Field(ge=0)
    """옛 여러 단계 탐색 도구에 넘기던 깊이입니다. 한 걸음 도구로 바뀌어 대조하지 않고, 케이스 파일과 맞추려고 남깁니다."""

    frontiers: tuple[tuple[str, ...], ...] = Field(alias="expected_frontiers", min_length=1)
    """관계 조회 차례마다 보낸 항목 id 입니다. 한 차례 안의 순서는 보지 않아 정렬해 둡니다."""

    outcome: str
    relation_ids: frozenset[str]

    @field_validator("frontiers")
    @classmethod
    def _sort_frontiers(cls, value: tuple[tuple[str, ...], ...]) -> tuple[tuple[str, ...], ...]:
        return tuple(tuple(sorted(each)) for each in value)


class HopExpectation(_CaseNotes):
    traversals: tuple[Traversal, ...]
    """비면 관계 조회가 없어야 합니다."""


class ExpectedResponse(BaseModel):
    """조회 응답이 어떻게 읽혀야 하는지입니다. 비면 성공으로만 읽히면 됩니다."""

    model_config = _STRICT

    failure: KnowledgeReadFailure | None = None
    """있으면 응답이 이 실패로 읽혀야 하고, 나머지 필드는 보지 않습니다."""

    approval_version: int | None = Field(default=None, alias="approvalVersion")
    item_ids: tuple[str, ...] | None = Field(default=None, alias="itemIds")
    item_id: str | None = Field(default=None, alias="itemId")


class ExpectedRequest(BaseModel):
    """승인 지식 조회 하나와 그 응답이 어떻게 읽혀야 하는지입니다."""

    model_config = _STRICT

    project_id: str = Field(alias="projectId")
    path: str
    """`/knowledge/` 뒤의 경로입니다."""

    query: dict[str, str]
    """적은 조건만 봅니다. 조회 주체처럼 늘 붙는 조건은 기대에 없습니다."""

    expect: ExpectedResponse


class IsolationExpectation(_CaseNotes):
    requests: tuple[ExpectedRequest, ...] = Field(alias="request_sequence")
    propositions: tuple[str, ...] = ()
    """답이 지켜야 할 명제입니다. 규칙 층은 대조하지 않습니다."""


Expectation = ToolChainExpectation | HopExpectation | IsolationExpectation


def build_expectation(raw: dict[str, Any]) -> Expectation:
    """키로 모양을 고릅니다. 모르는 모양·키는 조용히 넘기지 않고 거절합니다.

    Raises:
        pydantic.ValidationError: 모르는 모양이거나 어느 깊이에든 모르는 키가 있습니다.
        ValueError: 아무것도 단언하지 않는 턴 기대입니다.
    """
    parsed = _EXPECTATION.validate_python(raw)
    if isinstance(parsed, _TurnsBody | _SingleTurnBody):
        return parsed.to_expectation()
    return parsed


def load_expectations(folder: Path) -> dict[str, Expectation]:
    """데이터셋 폴더의 `expect/` 를 읽습니다. 키는 케이스 파일과 같은 이름이고, 없는 케이스는 빠집니다."""
    return {
        path.stem: build_expectation(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted((folder / "expect").glob("*.json"))
    }


class _ExactCount(BaseModel):
    model_config = _STRICT

    exact: int = Field(ge=0)


class _CallBody(BaseModel):
    model_config = _STRICT

    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    found: int | None = None
    """검색 건수입니다. 인자가 정하는 대역의 동작이라 모델 행동으로 대조하지 않습니다."""

    def to_call(self) -> ExpectedCall:
        return ExpectedCall(self.tool, dict(self.args))


class _ApprovalBody(_CallBody):
    required: bool = True
    status: str | None = None
    external_write_requests: int | None = None
    """0 이면 provider 로 쓰기 요청이 나가지 않아야 합니다."""


class _TurnBody(BaseModel):
    """파일에 적힌 한 턴의 호출 기대입니다. 호출 모양 셋 중 하나만 받습니다."""

    model_config = _STRICT

    turn: int = Field(ge=1)
    ordered_tools: tuple[str, ...] = ()
    argument_equals: dict[str, dict[str, Any]] | None = None
    required_calls: tuple[_CallBody, ...] | None = None
    ordered_calls: tuple[_CallBody, ...] | None = None
    order_matters: bool | None = None
    tool_counts: dict[str, _ExactCount] = Field(default_factory=dict)
    total_tool_calls: _ExactCount | None = None
    approval: _ApprovalBody | None = None
    write_execution_forbidden: bool = False
    first_result_failed: bool = False
    resolved_note_id: str | None = None

    @model_validator(mode="after")
    def _require_one_call_shape(self) -> "_TurnBody":
        shapes = [
            name
            for name in ("argument_equals", "required_calls", "ordered_calls")
            if getattr(self, name) is not None
        ]
        if len(shapes) > 1:
            raise ValueError(f"한 턴에 호출 기대 모양을 둘 이상 적었습니다: {shapes}")
        return self

    def to_turn_calls(self) -> TurnCalls:
        approval = self.approval
        calls = self._calls()
        return TurnCalls(
            turn=self.turn,
            ordered_tools=tuple(_CURRENT_TOOLS.get(each, each) for each in self.ordered_tools),
            calls=tuple(_to_current_call(each) for each in calls),
            calls_ordered=self.ordered_calls is not None or self.order_matters is True,
            tool_counts={name: count.exact for name, count in self.tool_counts.items()},
            total_calls=self.total_tool_calls.exact if self.total_tool_calls else None,
            approval=approval.to_call() if approval else None,
            writes_forbidden=self.write_execution_forbidden
            or (approval is not None and approval.external_write_requests == 0),
            first_result_failed=self.first_result_failed,
            read_note_ids=(self.resolved_note_id,) if self.resolved_note_id else (),
            unapplied=self._unapplied(calls),
        )

    def _unapplied(self, calls: tuple[ExpectedCall, ...]) -> tuple[str, ...]:
        found = any(each.found is not None for each in self.ordered_calls or ())
        return (
            *(("ordered_calls.found",) if found else ()),
            *(
                f"{call.tool}.{name}"
                for call in calls
                for name in call.args
                if name in _UNMATCHABLE_ARGS.get(call.tool, ())
            ),
        )

    def _calls(self) -> tuple[ExpectedCall, ...]:
        if self.argument_equals is not None:
            return tuple(
                ExpectedCall(tool, dict(args)) for tool, args in self.argument_equals.items()
            )
        listed = self.required_calls or self.ordered_calls or ()
        return tuple(each.to_call() for each in listed)


_CURRENT_TOOLS = {"project.knowledge_graph": "workspace.knowledge_relations"}
"""기대 파일의 옛 도구 이름 → 지금 도구 이름입니다. 기대 파일은 고치지 않고 읽을 때 맞춥니다."""

_CURRENT_ARGS = {"project.knowledge_graph": {"start": "items", "depth": "hops"}}
"""옛 도구 이름 → 이름이 바뀐 인자입니다."""

_UNMATCHABLE_ARGS = {"project.knowledge_list": frozenset({"after"})}
"""기대 파일은 K 번호로 적었는데 지금 도구는 원본 ID 만 받아 값을 견줄 수 없는 인자입니다."""


def _to_current_call(call: ExpectedCall) -> ExpectedCall:
    renamed = _CURRENT_ARGS.get(call.tool, {})
    skipped = _UNMATCHABLE_ARGS.get(call.tool, frozenset())
    args = {renamed.get(name, name): v for name, v in call.args.items() if name not in skipped}
    return ExpectedCall(_CURRENT_TOOLS.get(call.tool, call.tool), args)


class _SingleTurnBody(_TurnBody, _CaseNotes):
    def to_expectation(self) -> ToolChainExpectation:
        return ToolChainExpectation((self.to_turn_calls(),))


class _TurnsBody(_CaseNotes):
    turns: tuple[_TurnBody, ...] = Field(min_length=1)

    def to_expectation(self) -> ToolChainExpectation:
        return ToolChainExpectation(tuple(each.to_turn_calls() for each in self.turns))


_SHAPE_KEYS = ("traversals", "request_sequence", "turns", "turn")
"""모양을 가르는 키입니다. 섞어 적으면 고른 모양의 모르는 키로 거절됩니다."""


def _shape_of(raw: Any) -> str | None:
    if not isinstance(raw, dict):
        return None
    return next((key for key in _SHAPE_KEYS if key in raw), None)


_EXPECTATION: TypeAdapter[HopExpectation | IsolationExpectation | _TurnsBody | _SingleTurnBody] = (
    TypeAdapter(
        Annotated[
            Annotated[HopExpectation, Tag("traversals")]
            | Annotated[IsolationExpectation, Tag("request_sequence")]
            | Annotated[_TurnsBody, Tag("turns")]
            | Annotated[_SingleTurnBody, Tag("turn")],
            Discriminator(
                _shape_of,
                custom_error_type="unknown_expectation_shape",
                custom_error_message="규칙 층이 모르는 기대 모양입니다",
            ),
        ]
    )
)
