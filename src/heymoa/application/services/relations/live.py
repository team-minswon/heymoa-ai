"""실시간 cycle의 스냅샷을 관계 단계의 입력으로 옮깁니다.

새 명제는 server가 적용한 뒤에야 식별자를 갖습니다. 그래서 이번 배치가 아니라 **스냅숏에 있는
명제 중 아직 관계 판정을 받지 않은 것**이 이번 cycle의 도착입니다. 직전 배치의 경계를 셈하지
않고 판정받은 명제를 기록해 가르므로, 재처리로 늦게 선 명제나 상한에 밀린 명제도 빠지지 않습니다.

**안건은 후보 자리를 따로 받습니다.** 검색 몫에 섞으면 회의가 길어질수록 밀려나는데, 안건은 명제가
어디에 속하는지를 묻는 유일한 뼈대라 밀리면 소속이 끊깁니다.

그 밖의 후보는 실시간 분류와 같은 선별 색인·같은 순위 규칙으로 도착마다 고릅니다. 질의는 도착의
본문과 근거 발화입니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.interfaces.proposal_index import RelatedQueryDto
from heymoa.application.services.relations.candidates import CandidateScope
from heymoa.application.services.relations.endpoints import observe_changes
from heymoa.application.services.relations.stage import (
    RelationArrival,
    RelationCycle,
    RelationStage,
)
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["build_relation_cycle"]


async def build_relation_cycle(
    snapshot: LiveSnapshotDto,
    judged: frozenset[str],
    changes: Sequence[ChangeDto],
    stage: RelationStage,
) -> RelationCycle | None:
    """판정받지 않은 명제를 도착으로, 이번 배치의 원장 변경을 끝점 변화로 묶습니다.

    Args:
        judged: 관계 판정을 이미 받은 명제입니다(`RelationArrivals`).
        stage: 도착 상한·후보 상한과 검색 몫을 고르는 색인을 줍니다.

    Returns:
        도착도 끝점 변화도 없으면 `None`입니다. 이때 관계 단계를 부르지 않습니다.
    """
    policy = stage.policy
    observed = observe_changes(changes)
    waiting = sorted(
        (
            item
            for item in snapshot.proposals
            if not item.closed and item.id.to_string() not in judged
        ),
        key=lambda item: (item.created_sequence, item.id),
    )
    arrivals = await _arrivals(snapshot, waiting[: policy.max_arrivals], stage)
    if not arrivals and not observed:
        return None
    return RelationCycle(
        snapshot.note_id,
        arrivals,
        observed,
        {item.id.to_string(): item.kind for item in snapshot.proposals},
        {item.id.to_string(): item.revision for item in snapshot.proposals},
        {item.id.to_string(): item.content for item in snapshot.proposals},
        tuple(utterance.text for utterance in snapshot.window),
        deferred=len(waiting) - len(arrivals),
    )


async def _arrivals(
    snapshot: LiveSnapshotDto, arrived: Sequence[ProposalDto], stage: RelationStage
) -> tuple[RelationArrival, ...]:
    if not arrived:
        return ()
    open_proposals = [item for item in snapshot.proposals if not item.closed]
    arrived_ids = {item.id for item in arrived}
    agendas = tuple(
        item.id.to_string() for item in open_proposals if item.kind is ProposalKind.AGENDA
    )
    pool = [
        item
        for item in open_proposals
        if item.id not in arrived_ids and item.kind is not ProposalKind.AGENDA
    ]
    lines = {
        utterance.sequence: utterance.text for utterance in (*snapshot.window, *snapshot.batch)
    }
    utterances = [lines.get(item.last_evidence_sequence, "") for item in arrived]
    ranked = await stage.rank_related(
        snapshot.note_id,
        [
            RelatedQueryDto(item.id, f"{item.content} {utterance}".strip())
            for item, utterance in zip(arrived, utterances, strict=True)
        ],
        pool,
    )
    group = tuple(item.id.to_string() for item in arrived)
    limit = stage.policy.retrieval_candidates
    return tuple(
        _arrival(
            item,
            utterance,
            CandidateScope(group, agendas, tuple(p.id.to_string() for p in related[:limit])),
        )
        for item, utterance, related in zip(arrived, utterances, ranked, strict=True)
    )


def _arrival(proposal: ProposalDto, utterance: str, scope: CandidateScope) -> RelationArrival:
    """근거 발화는 가장 늦은 하나만 싣습니다. 스냅숏의 앞 맥락·배치 밖이면 비웁니다."""
    return RelationArrival(
        proposal.id.to_string(),
        proposal.content,
        utterance,
        f"sequence:{proposal.last_evidence_sequence}",
        scope,
    )
