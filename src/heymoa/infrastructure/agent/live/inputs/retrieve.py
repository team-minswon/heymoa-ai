from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    ShortlistedCandidate,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context_index import IndexedCandidate
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import CandidateStatus, SelectionChannel

__all__ = ["Retrieved", "retrieval_query", "retrieve"]


class _TokenCodec(Protocol):
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class Retrieved:
    heads: tuple[CandidateHead, ...]
    items: tuple[ShortlistedCandidate, ...]
    stale_excluded: int = 0
    """색인이 snapshot 보다 낡아서 이번 cycle 에서 뺀 후보 수입니다.

    **상시로 뜨면 피드 주기를 줄여야 한다는 신호입니다.** 빠진 후보를 겨냥한 정정은
    CREATE 중복으로 새로 섭니다.
    """


_RRF_K = 60
"""RRF 상수입니다. 관례값이고, 순위만 쓰므로 축의 스케일이 달라도 됩니다."""


def retrieval_query(window_texts: tuple[str, ...], batch_texts: tuple[str, ...], scope: str) -> str:
    """검색 질의를 만듭니다. **어느 전사를 질의로 쓸지가 정책입니다.**

    단일 호출로 돌아오면서 질의가 정제 명제에서 raw 전사로 되돌아왔습니다. 캐스케이드는
    detect 가 먼저 명제를 뽑아 깨끗한 문장으로 질의했는데, 단일 호출에는 그 단계가 없습니다.
    3축 설계의 전제가 거기 걸려 있으므로 남은 선택지를 정책으로 둡니다.

        batch          방금 발화만. 질의가 짧고 잡담이 덜 섞입니다
        window+batch   앞 맥락까지. 한국어에서 흔한 주어 생략을 살립니다 —
                       "월요일로 바꿉시다"에는 '배포'가 없고 window 에 있습니다

    **어느 쪽이 나은지는 모릅니다.** batch 만 쓰면 생략된 주어 때문에 관련 후보를 놓칠 수
    있고, window 까지 쓰면 이미 처리된 옛 발화가 질의를 흐립니다. 둘 다 그럴듯해서 팔로
    갈라 재야 합니다 — 지금 고르면 또 근거 없이 정하는 것입니다.

    놓치면 대가가 큽니다. 12칸에 못 든 후보는 `target` 슬롯 enum 에 없어서 **문법적으로 이을
    수 없고 CREATE 밖에 못 합니다.** near-duplicate 가 나는 자리입니다.
    """
    if scope == "batch":
        return " ".join(batch_texts)
    return " ".join((*window_texts, *batch_texts))


def retrieve(
    snapshot: ClassificationSnapshot,
    measured: Sequence[IndexedCandidate],
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
) -> Retrieved:
    """색인이 잰 세 축의 **순위**를 RRF 로 합칩니다.

        표면형  후보 content 와 현재 배치의 trigram 유사도
        의미    질의 임베딩과 후보 임베딩의 cosine
        식별자  후보 근거의 sequence 가 현재 구간에 얼마나 가까운가

    가중합을 쓰지 않습니다. 상수를 검증한 적이 없고, RRF 는 순위만 쓰므로 스케일이 다른
    축을 섞을 수 있습니다.

    **모양(`heads`)은 snapshot 이 주고 순위는 색인이 냅니다.** snapshot 후보 전문 소비를
    끊는 것은 후속입니다 — 먼저 두 판을 나란히 돌려 대조해야 합니다.
    """
    # **CLOSED 를 먼저 거릅니다.** 순위에 넣고 나중에 거르면 그것들이 12칸을 차지한 채
    # 사라져 모델이 보는 후보가 줄어듭니다. 실측: 후보 20(OPEN 10/CLOSED 10)에서 12칸을
    # 골랐는데 모델은 6개만 봤습니다. CLOSED 는 회의가 길수록 쌓이므로 낭비가 커집니다.
    candidates = tuple(
        item for item in snapshot.candidates if item.status is not CandidateStatus.CLOSED
    )
    if not candidates:
        return Retrieved((), ())
    indexed = {item.candidate_id: item for item in measured}
    fresh, stale = _fresh(candidates, indexed)
    if not fresh:
        return Retrieved((), (), stale)
    ranks, channels = _axes(fresh, indexed)
    fused = sorted(
        fresh,
        key=lambda item: (
            -sum(_contribution(rank, item.ordinal) for rank in ranks),
            item.ordinal,
        ),
    )
    return _select(fused, ranks, channels, tokenizer, policy, stale)


def _fresh(
    candidates: tuple[CandidateHead, ...], indexed: Mapping[Tsid, IndexedCandidate]
) -> tuple[tuple[CandidateHead, ...], int]:
    """순위에 세울 후보와, 색인이 **밀려서** 뺀 수를 함께 냅니다.

    빠지는 이유가 둘인데 처방이 반대입니다.

        색인이 밀렸다   snapshot 이 더 최신이거나 색인이 그 후보를 아직 모른다.
                       낡은 content 로 고른 CORRECT 대상은 apply 에서 죽으므로 빼고,
                       **셉니다** — 상시로 뜨면 피드 주기를 줄여야 합니다
        색인이 앞섰다   server 가 이미 닫았는데 snapshot 이 아직 OPEN 으로 싣고 있다.
                       빼기는 하되 **안 셉니다** — 여기 세면 멀쩡한 lane 을 두고
                       주기만 깎게 됩니다
    """
    fresh: list[CandidateHead] = []
    stale = 0
    for head in candidates:
        measured = indexed.get(head.candidate_id)
        if measured is None or head.revision > measured.revision:
            stale += 1
        elif measured.status is not CandidateStatus.CLOSED:
            fresh.append(head)
    return tuple(fresh), stale


def _axes(
    fresh: tuple[CandidateHead, ...], indexed: Mapping[Tsid, IndexedCandidate]
) -> tuple[list[dict[int, int]], list[SelectionChannel]]:
    ranks = [
        _rank(fresh, lambda item: indexed[item.candidate_id].surface),
        _rank(fresh, lambda item: float(indexed[item.candidate_id].last_evidence_sequence or 0)),
    ]
    channels = [SelectionChannel.SURFACE, SelectionChannel.IDENTIFIER]
    # **임베딩이 있는 후보끼리만 세웁니다.** 임베딩은 cycle 밖에서 채워지므로 방금 생긴
    # 후보에 아직 없는 것이 정상입니다. 그것까지 세우면 재지도 않은 축이 순위를 바꿉니다.
    embedded = tuple(item for item in fresh if indexed[item.candidate_id].semantic is not None)
    if embedded:
        ranks.append(_rank(embedded, lambda item: indexed[item.candidate_id].semantic or 0.0))
        channels.append(SelectionChannel.SEMANTIC)
    # **의미 축의 하위 경로입니다.** 후보 본문이 아니라 그 후보를 낳은 **배치**가 지금
    # 발화와 얼마나 닮았는가를 봅니다 — AMEND 로 content 가 바뀌어 표면형·의미 축에 안
    # 걸리는 후보가 여기서 돌아옵니다. 축 이름은 안 늘립니다.
    revived = tuple(item for item in fresh if indexed[item.candidate_id].revival_place is not None)
    if revived:
        ranks.append(_rank(revived, lambda item: -_revival(indexed[item.candidate_id])))
        channels.append(SelectionChannel.SEMANTIC)
    return ranks, channels


def _revival(measured: IndexedCandidate) -> float:
    """가까운 배치일수록 앞입니다. `_rank` 는 높은 점수를 1위로 두므로 뒤집습니다."""
    return float(measured.revival_place or 0)


def _contribution(rank: dict[int, int], ordinal: int) -> float:
    """그 축이 안 세운 후보는 그 축에서 점수를 못 받습니다."""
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
    stale: int,
) -> Retrieved:
    """토큰 예산을 넘는 후보는 절단하지 않고 건너뜁니다 (spec)."""
    selected: list[CandidateHead] = []
    items: list[ShortlistedCandidate] = []
    token_count = 0
    for candidate in fused:
        size = tokenizer.size_of(candidate.content)
        if token_count + size > policy.max_shortlist_tokens:
            continue
        best = min(
            (index for index in range(len(ranks)) if candidate.ordinal in ranks[index]),
            key=lambda index: ranks[index][candidate.ordinal],
        )
        selected.append(candidate)
        items.append(
            ShortlistedCandidate(candidate.ordinal, candidate.candidate_id, channels[best])
        )
        token_count += size
        if len(selected) == policy.max_shortlist_items:
            break
    return Retrieved(tuple(selected), tuple(items), stale)
