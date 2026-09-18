"""실시간 cycle의 스냅샷을 관계 단계의 입력으로 옮깁니다.

새 명제는 server가 적용한 뒤에야 식별자를 갖습니다. 그래서 이번 배치가 아니라 **직전 배치가
세운 명제**가 이번 cycle의 도착입니다.

**안건은 후보 자리를 따로 받습니다.** 검색 몫에 섞으면 회의가 길어질수록 밀려나는데, 안건은 명제가
어디에 속하는지를 묻는 유일한 뼈대라 밀리면 소속이 끊깁니다.

검색 축은 아직 붙이지 않았습니다. 그 밖의 후보는 최근 근거 순으로 채웁니다 — 실시간 분류가 쓰는
선별 색인을 관계에도 쓰는 것이 다음 자리입니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.live.change import Change
from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.candidates import CandidateScope
from heymoa.application.services.relations.endpoints import observe_changes
from heymoa.application.services.relations.stage import RelationArrival, RelationCycle
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["build_relation_cycle"]


def build_relation_cycle(
    snapshot: LiveSnapshot, from_sequence: int, changes: Sequence[Change], policy: RelationPolicy
) -> RelationCycle | None:
    """직전 배치의 명제를 도착으로, 이번 배치의 원장 변경을 끝점 변화로 묶습니다.

    Returns:
        도착도 끝점 변화도 없으면 `None`입니다. 이때 관계 단계를 부르지 않습니다.
    """
    observed = observe_changes(changes)
    arrivals = _arrivals(snapshot, from_sequence, policy)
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
    )


def _arrivals(
    snapshot: LiveSnapshot, from_sequence: int, policy: RelationPolicy
) -> tuple[RelationArrival, ...]:
    open_proposals = [item for item in snapshot.proposals if not item.closed]
    created = [
        item.created_sequence for item in open_proposals if item.created_sequence < from_sequence
    ]
    if not created:
        return ()
    latest = max(created)
    arrived = [item for item in open_proposals if item.created_sequence == latest]
    agendas = [item for item in open_proposals if item.kind is ProposalKind.AGENDA]
    others = sorted(
        (
            item
            for item in open_proposals
            if item.created_sequence != latest and item.kind is not ProposalKind.AGENDA
        ),
        key=lambda item: item.last_evidence_sequence,
        reverse=True,
    )
    scope = CandidateScope(
        tuple(item.id.to_string() for item in arrived),
        tuple(item.id.to_string() for item in agendas),
        tuple(item.id.to_string() for item in others)[: policy.retrieval_candidates],
    )
    return tuple(_arrival(item, scope) for item in arrived)


def _arrival(proposal: Proposal, scope: CandidateScope) -> RelationArrival:
    return RelationArrival(
        proposal.id.to_string(),
        proposal.content,
        "",
        f"sequence:{proposal.last_evidence_sequence}",
        scope,
    )
