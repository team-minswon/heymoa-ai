"""회의 뒤 모듈이 읽는 입력입니다. 실시간 경로가 남긴 기록 한 줄과 회의 전사로 만듭니다.

모듈은 이 모양만 압니다. 제품 DTO 에 묶지 않아서, 입력 파일 하나로 모듈을 혼자 돌릴 수 있습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of

__all__ = ["MeetingInputs", "Proposal", "Relation", "Utterance", "from_live_row"]

_RETRACTED = "RETRACTED"
_CLOSED_RELATIONS = frozenset({"REJECTED", "INVALID", "WITHDRAWN"})


@dataclass(frozen=True, slots=True)
class Utterance:
    sequence: int
    speaker: str | None
    text: str


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    kind: str
    content: str
    status: str
    sequences: tuple[int, ...]
    """인용한 발화 번호입니다. 오름차순입니다."""
    resolves: str | None

    @property
    def first_sequence(self) -> int:
        return self.sequences[0] if self.sequences else 1 << 30


@dataclass(frozen=True, slots=True)
class Relation:
    source: str
    target: str
    kind: str


@dataclass(frozen=True, slots=True)
class MeetingInputs:
    meeting_id: str
    utterances: tuple[Utterance, ...]
    proposals: tuple[Proposal, ...]
    """철회한 명제는 뺀 현재 명제입니다."""
    relations: tuple[Relation, ...]
    """열려 있고 두 끝점이 현재 명제인 관계입니다."""


def from_live_row(row: Mapping[str, Any], session: TranscriptSession) -> MeetingInputs:
    """`live_input` 기록 한 줄과 그 회의의 전사로 입력을 만듭니다."""
    sequence_of = {
        segment_id_of(session.session_id, line.sequence).to_string(): line.sequence
        for line in session.utterances
    }
    proposals = tuple(
        Proposal(
            item["id"],
            item["kind"],
            item["content"],
            item["status"],
            tuple(sorted({sequence_of[c["segment_id"]] for c in item["citations"]})),
            item["resolves"],
        )
        for item in row["proposals"]
        if item["close_reason"] != _RETRACTED
    )
    current = {item.id for item in proposals}
    relations = tuple(
        Relation(item["source"], item["target"], item["kind"])
        for item in row["relations"]
        if item["status"] not in _CLOSED_RELATIONS
        and item["source"] in current
        and item["target"] in current
    )
    utterances = tuple(
        Utterance(line.sequence, line.speaker, line.text) for line in session.utterances
    )
    return MeetingInputs(session.session_id, utterances, proposals, relations)
