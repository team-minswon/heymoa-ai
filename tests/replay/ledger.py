"""재생 보고가 쓰는 모양으로 벤치마크 원장을 감쌉니다.

적용 규칙은 `benchmarks.live.ledger` 하나이고 여기는 모양만 바꿉니다. 재생은 회의 하나를 돌므로 회의
id 를 들고, 변경마다 그 변경이 세운 명제를 (id, 순번) 짝으로 냅니다.
"""

from collections.abc import Sequence

from benchmarks.live.ledger import ProposalLedger
from heymoa.application.dto.live import ChangeDto, ProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import Operation

__all__ = ["ReplayLedger"]


class ReplayLedger:
    def __init__(self, note_id: Tsid) -> None:
        self._note_id = note_id
        self._ledger = ProposalLedger()

    @property
    def candidates(self) -> tuple[ProposalDto, ...]:
        """닫힌 것까지 세운 순서대로입니다."""
        return tuple(head.to_proposal() for head in self._ledger.proposals(self._note_id))

    @property
    def open_candidates(self) -> tuple[ProposalDto, ...]:
        """다음 스냅숏에 실을 명제입니다."""
        return tuple(head.to_proposal() for head in self._ledger.open_proposals(self._note_id))

    @property
    def ordinals(self) -> dict[str, int]:
        """명제 id → 세운 순번입니다. 변경의 `target` 을 명제로 되짚는 데 씁니다."""
        return {
            head.id.to_string(): ordinal
            for ordinal, head in enumerate(self._ledger.proposals(self._note_id), 1)
        }

    def apply(
        self, changes: Sequence[ChangeDto], *, from_sequence: int
    ) -> tuple[tuple[tuple[str, int], ...], ...]:
        """변경을 적용하고 변경마다 그것이 세운 명제의 (id, 순번) 을 냅니다.

        Raises:
            LedgerConflictError: 서버라면 run 을 거절했을 배치입니다. 아무것도 적용되지 않습니다.
        """
        touched = self._ledger.apply_changes(self._note_id, changes, from_sequence=from_sequence)
        ordinals = self.ordinals
        return tuple(
            tuple((each.to_string(), ordinals[each.to_string()]) for each in _created(change, ids))
            for change, ids in zip(changes, touched, strict=True)
        )


def _created(change: ChangeDto, touched: tuple[Tsid, ...]) -> tuple[Tsid, ...]:
    """원장이 건드린 id 중 새로 세운 명제입니다. RESOLVE 는 첫 자리가 닫힌 질문입니다."""
    if change.operation is Operation.CREATE:
        return touched
    if change.operation is Operation.RESOLVE:
        return touched[1:]
    return ()
