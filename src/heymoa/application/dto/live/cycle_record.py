"""한 주기의 기록 문서입니다. 시도 원장 `live_context_attempts.record` 의 모양과 버전을 여기서 정합니다.

한 문서의 부분들이라 한 파일에 삽니다. 식별자·번호·enum 값만 들고, 전사 본문과 명제 내용은
정본이 heymoa-server 라 들지 않습니다. 배열 순서가 곧 모델이 본 번호입니다.

키를 더하거나 뜻을 바꾸면 `schema_version` 을 올립니다. 읽는 쪽은 버전을 먼저 보고 파싱합니다.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from heymoa.domain.value_objects.change import DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind, SelectionChannel

__all__ = [
    "CycleRecord",
    "CycleRecordFailure",
    "Provenance",
    "RecordedChange",
    "RecordedDrop",
    "ShownProposal",
]


class _Document(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ShownProposal(_Document):
    """모델에게 보인 선별 명제 하나입니다. 자리가 곧 슬롯 번호입니다."""

    id: str
    revision: int
    channel: SelectionChannel
    said: list[str]
    """근거 원문 세그먼트 id 입니다. 지금은 채우는 배관이 없어 비어 있습니다."""


class RecordedChange(_Document):
    output_ordinal: int
    operation: Operation
    target_slot: int | None
    """겨냥한 선별 슬롯입니다. CREATE 면 `None` 입니다."""
    kind: ProposalKind | None
    """CREATE 가 세우는 종류입니다. 기존 명제를 바꾸면 `None` 입니다."""


class RecordedDrop(_Document):
    output_ordinal: int
    reason: DropReason
    target_slot: int | None


class Provenance(_Document):
    """이 주기를 만든 모델·프롬프트·선별의 버전입니다. 문서 모양의 버전과 다릅니다."""

    model: str
    prompt: str
    shortlist: str


class CycleRecord(_Document):
    """모델이 한 주기에 본 번호 표와 거기서 나온 변경·탈락입니다."""

    schema_version: Literal[1] = 1
    window: list[str]
    batch: list[str]
    proposals: list[ShownProposal]
    unindexed: int
    over_budget: int
    changes: list[RecordedChange]
    drops: list[RecordedDrop]
    produced_by: Provenance


class CycleRecordFailure(_Document):
    """기록을 조립하지 못한 주기입니다. 오류 종류만 남고 attempt 는 그대로 섭니다."""

    schema_version: Literal[1] = 1
    error: str
