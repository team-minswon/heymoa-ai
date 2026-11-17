"""후보 선별 색인 자리입니다. 지금은 스냅숏이 대신합니다.

피드도 DB 도 없는 자리라 색인이 비는데, 비면 신선도 판정이 후보를 전부 빼서 선별이 통째로
빕니다. 그 상태로는 모델이 CREATE 밖에 못 하는 것을 재게 됩니다.

**검색 점수를 재지 않습니다.** 전부 같게 두므로 순위는 스냅숏이 준 명제 순서가 정합니다.
축을 실제로 재려면 실물 인덱스가 필요하고, 그것은 검색이 판정 대상인 실험에서 세웁니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.search.proposal_index import (
    ProposalIndexReader,
    ProposalScoreDto,
    RelatedQueryDto,
    ShortlistQueryDto,
)

__all__ = ["SnapshotShortlistIndex"]


class SnapshotShortlistIndex(ProposalIndexReader):
    """스냅숏을 색인처럼 보이게 합니다.

    **회의별로 갈라 담습니다.** 한 칸에 담으면 세션을 겹쳐 돌릴 때 마지막 스냅숏이 다른
    세션의 질의에 답해서 실험이 오염됩니다.
    """

    def __init__(self) -> None:
        self._by_note: dict[Tsid, tuple[ProposalDto, ...]] = {}

    def mirror(self, snapshot: LiveSnapshotDto) -> LiveSnapshotDto:
        """이 회의가 지금 들고 있는 명제를 기억하고 스냅숏을 그대로 돌려줍니다."""
        self._by_note[snapshot.note_id] = snapshot.proposals
        return snapshot

    async def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        return self._flat(probe.note_id)

    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        return tuple(self._flat(note_id) for _ in probes)

    def _flat(self, note_id: Tsid) -> tuple[ProposalScoreDto, ...]:
        return tuple(
            ProposalScoreDto(proposal_id=proposal.id, surface=0.0, semantic=None)
            for proposal in self._by_note.get(note_id, ())
        )
