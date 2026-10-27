"""한 주기가 서버에서 읽어 온 회의의 한 장면입니다. 계약 이름은 여기 없습니다."""

from dataclasses import dataclass

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language

__all__ = ["LiveSnapshotDto", "SnapshotValidationError"]


class SnapshotValidationError(ValueError):
    """서버 스냅샷이 분류가 전제하는 불변식을 어겼습니다."""


@dataclass(frozen=True, slots=True)
class LiveSnapshotDto:
    """이번 배치와 그 앞 맥락, 그리고 지금 열려 있는 명제들입니다.

    불변식은 만들 때 검사합니다. 어긴 스냅샷은 존재하지 않아야 뒤 단계가 다시 확인하지
    않습니다.

    Raises:
        SnapshotValidationError: 배치 범위가 스냅샷 범위를 벗어나거나, 배치 sequence 가
            `from_sequence..to_sequence` 와 빠짐없이 같지 않거나, 앞 맥락이 오름차순이
            아니거나 배치 앞이 아니거나, 회의 종료 상태와 경계가 어긋날 때.
    """

    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None
    from_sequence: int
    to_sequence: int
    context_from_sequence: int | None
    """앞 맥락을 어디서부터 받았는지입니다. 앞 맥락이 없으면 `None` 입니다.

    렌더가 토큰 예산으로 다시 자르므로 모델이 실제로 본 범위와 다를 수 있습니다.
    """
    window: tuple[UtteranceDto, ...]
    batch: tuple[UtteranceDto, ...]
    proposals: tuple[ProposalDto, ...]
    language: Language = Language.KO

    def __post_init__(self) -> None:
        self._require_boundary()
        self._require_batch()
        self._require_window()
        self._require_proposals()

    def _require_boundary(self) -> None:
        if self.meeting_ended and self.boundary_sequence is None:
            raise SnapshotValidationError("종료된 회의에는 종료 경계가 필요합니다")
        if not self.meeting_ended and self.boundary_sequence is not None:
            raise SnapshotValidationError("진행 중 회의에는 종료 경계가 없어야 합니다")

    def _require_batch(self) -> None:
        upper_bound = self.boundary_sequence if self.meeting_ended else self.max_sequence
        if self.from_sequence < 1 or self.to_sequence < self.from_sequence or not self.batch:
            raise SnapshotValidationError("batch 범위와 segment가 올바르지 않습니다")
        if upper_bound is None or self.to_sequence > upper_bound or upper_bound > self.max_sequence:
            raise SnapshotValidationError("batch와 종료 경계가 snapshot 범위를 벗어났습니다")
        expected = tuple(range(self.from_sequence, self.to_sequence + 1))
        if tuple(utterance.sequence for utterance in self.batch) != expected:
            raise SnapshotValidationError("batch sequence는 빠짐없이 연속이어야 합니다")
        if any(not utterance.text for utterance in self.batch):
            raise SnapshotValidationError("확정 전사는 비어 있을 수 없습니다")

    def _require_window(self) -> None:
        sequences = tuple(utterance.sequence for utterance in self.window)
        if sequences != tuple(sorted(set(sequences))) or any(
            sequence >= self.from_sequence for sequence in sequences
        ):
            raise SnapshotValidationError("이전 전사의 sequence가 올바르지 않습니다")
        if any(utterance.sequence < 1 or not utterance.text for utterance in self.window):
            raise SnapshotValidationError("이전 전사의 sequence와 text가 올바르지 않습니다")

    def _require_proposals(self) -> None:
        ids = tuple(proposal.id for proposal in self.proposals)
        if len(set(ids)) != len(ids):
            raise SnapshotValidationError("명제 ID는 snapshot 안에서 유일해야 합니다")
        for proposal in self.proposals:
            if (
                proposal.revision < 1
                or proposal.created_sequence < 1
                or proposal.last_evidence_sequence < 1
            ):
                raise SnapshotValidationError("명제 숫자 필드가 허용 범위를 벗어났습니다")
