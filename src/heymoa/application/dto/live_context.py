from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.live.change import Change, Dropped
from heymoa.application.dto.live.model_input import ModelInput
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
)


class _TextMeasure(Protocol):
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class SnapshotSegment:
    segment_id: Tsid
    sequence: int
    text: str
    started_at_ms: int = 0
    """회의 시작 기준 발화 시각입니다. 판단에는 안 쓰고 검색 결과의 시각 표기로만 갑니다."""


@dataclass(frozen=True, slots=True)
class CandidateHead:
    candidate_id: Tsid
    ordinal: int
    revision: int
    kind: CandidateKind
    status: CandidateStatus
    close_reason: CloseReason | None
    content: str
    created_sequence: int
    last_evidence_sequence: int
    ai_semantic_revision_count: int


@dataclass(frozen=True, slots=True)
class ClassificationSnapshot:
    snapshot_key: str
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None
    from_sequence: int
    to_sequence: int

    context_from_sequence: int | None
    """이전 전사를 **어디서부터 받았는지**입니다. 이전 전사가 없으면 `None`입니다.

    **렌더 범위와 다릅니다.** 렌더는 300-token 예산에서 잘리므로 line map의 WINDOW는 이보다
    좁을 수 있습니다. `snapshotKey`는 발행한 스냅샷을 묶은 값이라 받는 쪽이 이 값으로 같은
    스냅샷을 다시 세워야 합니다 — 렌더 결과로 되짚으면 반드시 갈립니다.

    **기본값을 두지 않습니다.** 계약이 required nullable이라 안 싣는 producer가 있으면
    그것이 드러나야 합니다.
    """

    batch: tuple[SnapshotSegment, ...]
    before_sequence: tuple[SnapshotSegment, ...]
    candidates: tuple[CandidateHead, ...]


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    """한 주기의 판정입니다. 모델이 본 것(`model_input`)과 거기서 나온 변경·탈락입니다."""

    model_input: ModelInput
    changes: tuple[Change, ...]
    drops: tuple[Dropped, ...]
    raw_delta_count: int
    """모델이 낸 항목 수입니다. 버린 것도 셉니다."""
    semantic_unit_count: int
    raw_delta_saturated: bool
    semantic_unit_saturated: bool
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str
    analysis: str = ""
    """모델이 두 배열보다 먼저 채운 칸입니다. **진단용이고 wire payload 에 안 실립니다.**

    이것이 없으면 아무것도 안 낸 cycle 을 개수로만 셀 수 있습니다 — 우리 회의 표본에서
    628 중 263 (41.9%) 이 그랬고, AI Hub 대조군에서는 547 중 43 (7.9%) 이었습니다.
    5 배 차이의 이유를 「내용이 없었다 / 전사를 못 읽었다 / 프롬프트가 보수적이다」로
    가르려면 그 cycle 이 무엇을 보고 무슨 생각을 했는지가 있어야 합니다.
    """

    @property
    def partial_invalid(self) -> bool:
        return bool(self.drops)


def validate_snapshot(snapshot: ClassificationSnapshot, tokenizer: _TextMeasure) -> None:
    from heymoa.application.dto.snapshot_validation import validate_snapshot as validate

    validate(snapshot, tokenizer)
