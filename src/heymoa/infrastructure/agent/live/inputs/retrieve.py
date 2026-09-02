"""이번 발화와 관련 있는 명제를 고릅니다. 색인이 축을 재고 여기서 순위를 합칩니다.

    표면형    명제 content 와 이번 발화의 trigram 유사도
    의미      질의 임베딩과 명제 임베딩의 cosine
    식별자    명제의 마지막 근거 sequence 가 지금 구간에 얼마나 가까운가
    되살리기  이번 발화와 가장 닮은 전사 덩어리가 낳은 명제

가중합을 쓰지 않습니다. 상수를 검증한 적이 없고, RRF 는 순위만 쓰므로 스케일이 다른 축을
섞을 수 있습니다.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Protocol

from heymoa.application.dto.live import ModelInput, Proposal, ShortlistedProposal
from heymoa.application.dto.live_context import CandidateHead, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context_index import IndexedCandidate
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import CandidateStatus, SelectionChannel

__all__ = ["retrieval_query", "retrieve"]


class _TokenCodec(Protocol):
    def size_of(self, text: str) -> int: ...


_RRF_K = 60
"""RRF 상수입니다. 관례값이고, 순위만 쓰므로 축의 스케일이 달라도 됩니다."""


def retrieval_query(model_input: ModelInput, scope: str) -> str:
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


def retrieve(
    model_input: ModelInput,
    snapshot: ClassificationSnapshot,
    measured: Sequence[IndexedCandidate],
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
) -> ModelInput:
    """명제를 채운 모델 입력을 냅니다. 순서가 곧 슬롯 번호입니다."""
    # **닫힌 명제를 먼저 거릅니다.** 순위에 넣고 나중에 거르면 그것들이 12칸을 차지한 채
    # 사라져 모델이 보는 명제가 줄어듭니다. 실측: 20개(열림 10/닫힘 10)에서 12칸을
    # 골랐는데 모델은 6개만 봤습니다.
    candidates = tuple(
        item for item in snapshot.candidates if item.status is not CandidateStatus.CLOSED
    )
    if not candidates:
        return model_input
    indexed = {item.candidate_id: item for item in measured}
    ranks, channels = _axes(candidates, indexed)
    fused = sorted(
        candidates,
        key=lambda item: (
            -sum(_contribution(rank, item.ordinal) for rank in ranks),
            item.ordinal,
        ),
    )
    unindexed = sum(1 for head in candidates if head.candidate_id not in indexed)
    proposals = _select(fused, ranks, channels, tokenizer, policy)
    return replace(model_input, proposals=proposals, unindexed=unindexed)


def _axes(
    candidates: tuple[CandidateHead, ...], indexed: Mapping[Tsid, IndexedCandidate]
) -> tuple[list[dict[int, int]], list[SelectionChannel]]:
    """축마다 그 축을 잴 수 있는 명제끼리만 세웁니다.

    **색인이 모르는 명제도 식별자 축에는 섭니다.** 검색 축이 없다고 순위에서 빼면 그
    명제를 겨냥할 문법이 사라져 모델이 새 명제로 중복을 세웁니다.
    """
    ranks = []
    channels = []
    surfaced = _measurable(candidates, indexed, lambda item: item.surface)
    if surfaced:
        ranks.append(_rank(surfaced, lambda item: indexed[item.candidate_id].surface))
        channels.append(SelectionChannel.SURFACE)
    ranks.append(_rank(candidates, lambda item: float(item.last_evidence_sequence)))
    channels.append(SelectionChannel.IDENTIFIER)
    # **임베딩이 있는 명제끼리만 세웁니다.** 임베딩은 cycle 밖에서 채워지므로 방금 생긴
    # 명제에 아직 없는 것이 정상입니다. 그것까지 세우면 재지도 않은 축이 순위를 바꿉니다.
    embedded = _measurable(candidates, indexed, lambda item: item.semantic)
    if embedded:
        ranks.append(_rank(embedded, lambda item: indexed[item.candidate_id].semantic or 0.0))
        channels.append(SelectionChannel.SEMANTIC)
    # **의미 축의 하위 경로입니다.** 명제 본문이 아니라 그 명제를 낳은 **덩어리**가 지금
    # 발화와 얼마나 닮았는가를 봅니다 — 내용이 바뀌어 표면형·의미 축에 안 걸리는 명제가
    # 여기서 돌아옵니다. 축 이름은 안 늘립니다.
    revived = _measurable(candidates, indexed, lambda item: item.revival_place)
    if revived:
        ranks.append(
            _rank(revived, lambda item: -float(indexed[item.candidate_id].revival_place or 0))
        )
        channels.append(SelectionChannel.SEMANTIC)
    return ranks, channels


def _measurable(
    candidates: tuple[CandidateHead, ...],
    indexed: Mapping[Tsid, IndexedCandidate],
    axis: Callable[[IndexedCandidate], float | None],
) -> tuple[CandidateHead, ...]:
    return tuple(
        head
        for head in candidates
        if (measured := indexed.get(head.candidate_id)) is not None and axis(measured) is not None
    )


def _contribution(rank: dict[int, int], ordinal: int) -> float:
    """그 축이 안 세운 명제는 그 축에서 점수를 못 받습니다."""
    place = rank.get(ordinal)
    return 0.0 if place is None else 1.0 / (_RRF_K + place)


def _rank(
    candidates: tuple[CandidateHead, ...], score: Callable[[CandidateHead], float]
) -> dict[int, int]:
    """높은 점수가 1위입니다. 동점은 ordinal 로 풉니다."""
    ordered = sorted(candidates, key=lambda item: (-score(item), item.ordinal))
    return {item.ordinal: position for position, item in enumerate(ordered, start=1)}


def _select(
    fused: list[CandidateHead],
    ranks: list[dict[int, int]],
    channels: list[SelectionChannel],
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ShortlistedProposal, ...]:
    """토큰 예산을 넘는 명제는 절단하지 않고 건너뜁니다 (spec)."""
    selected: list[ShortlistedProposal] = []
    token_count = 0
    for candidate in fused:
        size = tokenizer.size_of(candidate.content)
        if token_count + size > policy.max_shortlist_tokens:
            continue
        best = min(
            (index for index in range(len(ranks)) if candidate.ordinal in ranks[index]),
            key=lambda index: ranks[index][candidate.ordinal],
        )
        # 근거 원문(`said`)은 아직 비어 있습니다. 채우는 것은 출력 문법 이슈가 받습니다.
        selected.append(ShortlistedProposal(_proposal(candidate), channels[best], ()))
        token_count += size
        if len(selected) == policy.max_shortlist_items:
            break
    return tuple(selected)


def _proposal(head: CandidateHead) -> Proposal:
    return Proposal(
        id=head.candidate_id,
        revision=head.revision,
        kind=head.kind,
        content=head.content,
        closed=head.status is CandidateStatus.CLOSED,
        created_sequence=head.created_sequence,
        last_evidence_sequence=head.last_evidence_sequence,
    )
