"""이번 발화와 관련 있는 명제를 고릅니다. 색인이 축을 재고 여기서 순위를 합칩니다.

표면형    명제 content 와 이번 발화의 trigram 유사도
의미      질의 임베딩과 명제 임베딩의 cosine
식별자    명제의 마지막 인용 sequence 가 지금 구간에 얼마나 가까운가
되살리기  이번 발화와 가장 닮은 전사 덩어리가 낳은 명제
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.live import ModelInputDto, ProposalDto, ShortlistedProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.search.proposal_index import ProposalScoreDto
from heymoa.application.policies.classification import (
    ClassificationPolicy,
    RetrievalPolicy,
    RetrievalScope,
)
from heymoa.application.services.rank_fusion import fused_score, ranks_of
from heymoa.domain.value_objects.proposals.proposal import SelectionChannel

__all__ = ["build_retrieval_query", "rank_proposals", "retrieve_proposals"]

type _Rank = dict[Tsid, int]
"""명제 id → 그 축에서의 순위(1 이 최고)입니다. 그 축이 안 세운 명제는 키가 없습니다."""
type _Fusion = ClassificationPolicy | RetrievalPolicy
"""축 가중치와 RRF 상수를 읽는 자리입니다. 분류 선별과 관계 후보가 같은 값을 씁니다."""


def build_retrieval_query(model_input: ModelInputDto, scope: RetrievalScope) -> str:
    """정책이 고른 전사로 검색 질의를 만듭니다.

    batch          방금 발화만 씁니다
    window+batch   앞 맥락까지 씁니다
    """
    batch = (utterance.text for utterance in model_input.batch)
    if scope == "batch":
        return " ".join(batch)
    return " ".join((*(utterance.text for utterance in model_input.window), *batch))


def retrieve_proposals(
    model_input: ModelInputDto,
    proposals: Sequence[ProposalDto],
    measured: Sequence[ProposalScoreDto],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ModelInputDto:
    """명제를 채운 모델 입력을 만듭니다. 순서가 곧 슬롯 번호입니다.

    Args:
        model_input: 전사만 채워진 모델 입력입니다.
        proposals: 스냅샷이 준 순서대로의 명제입니다. 이 순서로 동점을 풉니다.
        measured: 색인이 잰 축별 값입니다. 여기 없는 명제도 식별자 축에는 섭니다.
        tokenizer: 명제 본문의 토큰 수를 잴 때만 씁니다.
        policy: 슬롯 수와 토큰 예산입니다.

    Returns:
        `proposals` 와 `unindexed` 를 채운 새 모델 입력입니다.
    """
    open_proposals = tuple(item for item in proposals if not item.closed)
    if not open_proposals:
        return model_input
    indexed = {item.proposal_id: item for item in measured}
    fused, ranks, channels = _fuse(open_proposals, indexed, policy)
    unindexed = sum(1 for item in open_proposals if item.id not in indexed)
    selected, over_budget = _select_within_budget(fused, ranks, channels, tokenizer, policy)
    return replace(model_input, proposals=selected, unindexed=unindexed, over_budget=over_budget)


def rank_proposals(
    proposals: Sequence[ProposalDto], measured: Sequence[ProposalScoreDto], policy: _Fusion
) -> tuple[ProposalDto, ...]:
    """열린 명제를 분류 선별과 같은 규칙으로 줄 세웁니다. 예산과 칸 수는 부르는 쪽이 자릅니다."""
    open_proposals = tuple(item for item in proposals if not item.closed)
    indexed = {item.proposal_id: item for item in measured}
    return tuple(_fuse(open_proposals, indexed, policy)[0])


def _fuse(
    proposals: tuple[ProposalDto, ...], indexed: Mapping[Tsid, ProposalScoreDto], policy: _Fusion
) -> tuple[list[ProposalDto], list[_Rank], list[SelectionChannel]]:
    """축마다 세운 순위를 RRF 로 합칩니다. 동점은 스냅숏 순서로 풉니다."""
    order = {item.id: position for position, item in enumerate(proposals)}
    ranks, channels, weights = _rank_axes(proposals, indexed, order, policy)
    fused = sorted(
        proposals,
        key=lambda item: (
            -fused_score(ranks, item.id, k=policy.rrf_k, weights=weights),
            order[item.id],
        ),
    )
    return fused, ranks, channels


def _rank_axes(
    proposals: tuple[ProposalDto, ...],
    indexed: Mapping[Tsid, ProposalScoreDto],
    order: Mapping[Tsid, int],
    policy: _Fusion,
) -> tuple[list[_Rank], list[SelectionChannel], list[float]]:
    """축마다 그 축을 잴 수 있는 명제끼리 줄 세웁니다. 가중치가 0 인 축은 건너뜁니다.

    색인이 모르는 명제도 식별자 축에는 섭니다.
    """
    ranks: list[_Rank] = []
    channels: list[SelectionChannel] = []
    weights: list[float] = []

    def add(rank: _Rank, channel: SelectionChannel, weight: float) -> None:
        if weight > 0:
            ranks.append(rank)
            channels.append(channel)
            weights.append(weight)

    surfaced = _measured_on(proposals, indexed, lambda item: item.surface)
    if surfaced:
        add(
            ranks_of({item.id: indexed[item.id].surface for item in surfaced}, order),
            SelectionChannel.SURFACE,
            policy.surface_weight,
        )
    add(
        ranks_of({item.id: float(item.last_evidence_sequence) for item in proposals}, order),
        SelectionChannel.IDENTIFIER,
        policy.identifier_weight,
    )
    embedded = _measured_on(proposals, indexed, lambda item: item.semantic)
    if embedded:
        add(
            ranks_of({item.id: indexed[item.id].semantic or 0.0 for item in embedded}, order),
            SelectionChannel.SEMANTIC,
            policy.semantic_weight,
        )
    revived = _measured_on(proposals, indexed, lambda item: item.revival_place)
    if revived:
        add(
            ranks_of(
                {item.id: -float(indexed[item.id].revival_place or 0) for item in revived}, order
            ),
            SelectionChannel.SEMANTIC,
            policy.revival_weight,
        )
    if not ranks:
        add(
            ranks_of({item.id: float(item.last_evidence_sequence) for item in proposals}, order),
            SelectionChannel.IDENTIFIER,
            1.0,
        )
    return ranks, channels, weights


def _measured_on(
    proposals: tuple[ProposalDto, ...],
    indexed: Mapping[Tsid, ProposalScoreDto],
    axis: Callable[[ProposalScoreDto], float | None],
) -> tuple[ProposalDto, ...]:
    return tuple(
        item
        for item in proposals
        if (measured := indexed.get(item.id)) is not None and axis(measured) is not None
    )


def _select_within_budget(
    fused: list[ProposalDto],
    ranks: list[_Rank],
    channels: list[SelectionChannel],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[tuple[ShortlistedProposalDto, ...], int]:
    """토큰 예산 안에서 명제를 고릅니다. 예산을 넘는 명제는 자르지 않고 건너뜁니다.

    Returns:
        고른 명제와, 예산에 밀려 건너뛴 명제 수입니다.
    """
    selected: list[ShortlistedProposalDto] = []
    over_budget = 0
    token_count = 0
    for proposal in fused:
        standing = [index for index in range(len(ranks)) if proposal.id in ranks[index]]
        if not standing:
            continue
        size = tokenizer.size_of(proposal.content)
        if token_count + size > policy.max_shortlist_tokens:
            over_budget += 1
            continue
        best = min(standing, key=lambda index: ranks[index][proposal.id])
        selected.append(ShortlistedProposalDto(proposal, channels[best], ()))
        token_count += size
        if len(selected) == policy.max_shortlist_items:
            break
    return tuple(selected), over_budget
