"""이번 발화와 관련 있는 명제를 고릅니다. 색인이 축을 재고 여기서 순위를 합칩니다.

    표면형    명제 content 와 이번 발화의 trigram 유사도
    의미      질의 임베딩과 명제 임베딩의 cosine
    식별자    명제의 마지막 인용 sequence 가 지금 구간에 얼마나 가까운가
    되살리기  이번 발화와 가장 닮은 전사 덩어리가 낳은 명제

가중합을 쓰지 않습니다. 상수를 검증한 적이 없고, RRF 는 순위만 쓰므로 스케일이 다른 축을
섞을 수 있습니다.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.live import ModelInput, Proposal, ShortlistedProposal
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.proposal_index import IndexedProposal
from heymoa.application.policies.classification import ClassificationPolicy, RetrievalScope
from heymoa.domain.value_objects.proposal import SelectionChannel

__all__ = ["build_retrieval_query", "retrieve_proposals"]

_RRF_K = 60
"""RRF 상수입니다. 관례값이고, 순위만 쓰므로 축의 스케일이 달라도 됩니다."""

type _Rank = dict[Tsid, int]
"""명제 id → 그 축에서의 순위(1 이 최고)입니다. 그 축이 안 세운 명제는 키가 없습니다."""


def build_retrieval_query(model_input: ModelInput, scope: RetrievalScope) -> str:
    """검색 질의를 만듭니다. **어느 전사를 질의로 쓸지가 정책입니다.**

        batch          방금 발화만. 질의가 짧고 잡담이 덜 섞입니다
        window+batch   앞 맥락까지. 한국어에서 흔한 주어 생략을 살립니다 —
                       "월요일로 바꿉시다"에는 '배포'가 없고 앞 맥락에 있습니다

    **어느 쪽이 나은지는 모릅니다.** 둘 다 그럴듯해서 팔로 갈라 재야 합니다. 놓치면 대가가
    큽니다 — 12칸에 못 든 명제는 슬롯이 없어 문법적으로 이을 수 없고 새 명제로 중복됩니다.
    """
    batch = (utterance.text for utterance in model_input.batch)
    if scope == "batch":
        return " ".join(batch)
    return " ".join((*(utterance.text for utterance in model_input.window), *batch))


def retrieve_proposals(
    model_input: ModelInput,
    proposals: Sequence[Proposal],
    measured: Sequence[IndexedProposal],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ModelInput:
    """명제를 채운 모델 입력을 냅니다. 순서가 곧 슬롯 번호입니다.

    Args:
        model_input: 전사만 채워진 모델 입력.
        proposals: 스냅샷이 준 순서대로의 명제. 이 순서가 동점을 풉니다.
        measured: 색인이 잰 축별 값. 여기 없는 명제도 식별자 축에는 섭니다.
        tokenizer: 명제 본문의 토큰 수를 재는 데만 씁니다.
        policy: 슬롯 수와 토큰 예산.

    Returns:
        `proposals` 와 `unindexed` 가 채워진 새 모델 입력.
    """
    # **닫힌 명제를 먼저 거릅니다.** 순위에 넣고 나중에 거르면 그것들이 12칸을 차지한 채
    # 사라져 모델이 보는 명제가 줄어듭니다. 실측: 20개(열림 10/닫힘 10)에서 12칸을
    # 골랐는데 모델은 6개만 봤습니다.
    open_proposals = tuple(item for item in proposals if not item.closed)
    if not open_proposals:
        return model_input
    indexed = {item.proposal_id: item for item in measured}
    order = {item.id: position for position, item in enumerate(open_proposals)}
    ranks, channels = _rank_axes(open_proposals, indexed, order)
    fused = sorted(
        open_proposals,
        key=lambda item: (-sum(_rrf_contribution(rank, item.id) for rank in ranks), order[item.id]),
    )
    unindexed = sum(1 for item in open_proposals if item.id not in indexed)
    selected, over_budget = _select_within_budget(fused, ranks, channels, tokenizer, policy)
    return replace(model_input, proposals=selected, unindexed=unindexed, over_budget=over_budget)


def _rank_axes(
    proposals: tuple[Proposal, ...],
    indexed: Mapping[Tsid, IndexedProposal],
    order: Mapping[Tsid, int],
) -> tuple[list[_Rank], list[SelectionChannel]]:
    """축마다 그 축을 잴 수 있는 명제끼리만 세웁니다.

    **색인이 모르는 명제도 식별자 축에는 섭니다.** 검색 축이 없다고 순위에서 빼면 그
    명제를 겨냥할 문법이 사라져 모델이 새 명제로 중복을 세웁니다.
    """
    ranks: list[_Rank] = []
    channels: list[SelectionChannel] = []
    surfaced = _measured_on(proposals, indexed, lambda item: item.surface)
    if surfaced:
        ranks.append(_rank_by(surfaced, lambda item: indexed[item.id].surface, order))
        channels.append(SelectionChannel.SURFACE)
    ranks.append(_rank_by(proposals, lambda item: float(item.last_evidence_sequence), order))
    channels.append(SelectionChannel.IDENTIFIER)
    # **임베딩이 있는 명제끼리만 세웁니다.** 임베딩은 cycle 밖에서 채워지므로 방금 생긴
    # 명제에 아직 없는 것이 정상입니다. 그것까지 세우면 재지도 않은 축이 순위를 바꿉니다.
    embedded = _measured_on(proposals, indexed, lambda item: item.semantic)
    if embedded:
        ranks.append(_rank_by(embedded, lambda item: indexed[item.id].semantic or 0.0, order))
        channels.append(SelectionChannel.SEMANTIC)
    # **의미 축의 하위 경로입니다.** 명제 본문이 아니라 그 명제를 낳은 **덩어리**가 지금
    # 발화와 얼마나 닮았는가를 봅니다 — 내용이 바뀌어 표면형·의미 축에 안 걸리는 명제가
    # 여기서 돌아옵니다. 축 이름은 안 늘립니다.
    revived = _measured_on(proposals, indexed, lambda item: item.revival_place)
    if revived:
        ranks.append(
            _rank_by(revived, lambda item: -float(indexed[item.id].revival_place or 0), order)
        )
        channels.append(SelectionChannel.SEMANTIC)
    return ranks, channels


def _measured_on(
    proposals: tuple[Proposal, ...],
    indexed: Mapping[Tsid, IndexedProposal],
    axis: Callable[[IndexedProposal], float | None],
) -> tuple[Proposal, ...]:
    return tuple(
        item
        for item in proposals
        if (measured := indexed.get(item.id)) is not None and axis(measured) is not None
    )


def _rrf_contribution(rank: _Rank, proposal_id: Tsid) -> float:
    """그 축이 안 세운 명제는 그 축에서 점수를 못 받습니다."""
    place = rank.get(proposal_id)
    return 0.0 if place is None else 1.0 / (_RRF_K + place)


def _rank_by(
    proposals: tuple[Proposal, ...],
    score: Callable[[Proposal], float],
    order: Mapping[Tsid, int],
) -> _Rank:
    """높은 점수가 1위입니다. 동점은 스냅샷 순서로 풉니다."""
    ordered = sorted(proposals, key=lambda item: (-score(item), order[item.id]))
    return {item.id: position for position, item in enumerate(ordered, start=1)}


def _select_within_budget(
    fused: list[Proposal],
    ranks: list[_Rank],
    channels: list[SelectionChannel],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[tuple[ShortlistedProposal, ...], int]:
    """토큰 예산을 넘는 명제는 절단하지 않고 건너뜁니다 (spec).

    Returns:
        고른 명제와, 예산에 밀려 건너뛴 명제 수.
    """
    selected: list[ShortlistedProposal] = []
    over_budget = 0
    token_count = 0
    for proposal in fused:
        size = tokenizer.size_of(proposal.content)
        if token_count + size > policy.max_shortlist_tokens:
            over_budget += 1
            continue
        best = min(
            (index for index in range(len(ranks)) if proposal.id in ranks[index]),
            key=lambda index: ranks[index][proposal.id],
        )
        # 인용한 발화 원문(`said`)은 아직 비어 있습니다. 채우는 것은 출력 문법 이슈가 받습니다.
        selected.append(ShortlistedProposal(proposal, channels[best], ()))
        token_count += size
        if len(selected) == policy.max_shortlist_items:
            break
    return tuple(selected), over_budget
