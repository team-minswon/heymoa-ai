import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from math import sqrt
from typing import Protocol
from unicodedata import normalize

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    ShortlistedCandidate,
)
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import CandidateStatus, SelectionChannel

__all__ = ["Retrieved", "Vectors", "retrieval_query", "retrieve"]

_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_ISO_DATE = re.compile(
    r"(?<![A-Za-z0-9_])[0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])(?![A-Za-z0-9_])"
)
_ASCII_IDENTIFIER = re.compile(
    r"(?<![A-Za-z0-9_])(?=[A-Za-z0-9._:/-]*[A-Za-z])"
    r"(?:[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)+|"
    r"(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]+|[A-Z]{2,}[A-Z0-9]*)"
    r"(?![A-Za-z0-9_])"
)
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|\.[0-9]+)"
    r"(?:%|퍼센트)?(?![A-Za-z0-9_])"
)


class _TokenCodec(Protocol):
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class Retrieved:
    heads: tuple[CandidateHead, ...]
    items: tuple[ShortlistedCandidate, ...]


@dataclass(frozen=True, slots=True)
class Vectors:
    """의미 축 재료입니다. 없으면 두 축으로 돕니다 — 기존 동기 호출이 그대로 삽니다."""

    query: tuple[float, ...]
    candidates: Mapping[int, tuple[float, ...]]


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
    query: str,
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
    vectors: Vectors | None = None,
) -> Retrieved:
    """세 축의 **순위**를 RRF 로 합칩니다.

        최근    -last_evidence_sequence          방금 말한 것
        키워드  단어 ∪ 식별자 Jaccard 와 3-gram containment 의 최댓값
        의미    임베딩 cosine                     다른 말로 같은 것을 말한 것

    **질의는 raw 전사입니다.** 3축 설계는 detect 가 뽑은 정제 명제를 전제로 했는데 단일
    호출에는 그 단계가 없습니다. 전사 한 창에는 durable 명제와 잡담이 섞여 있어서 잡담이
    세 축을 함께 흔듭니다 — 무엇을 질의로 쓸지는 `retrieval_query` 가 정책으로 갖습니다.

    가중합을 쓰지 않습니다. 이전 구현은 `0.35·lexical + 0.35·containment + 0.20·identifier
    + 0.10·cue` 였는데, 상수 넷을 검증한 적이 없고 `lexical` 과 `containment` 가 상관돼
    같은 축을 두 번 셌습니다. RRF 는 순위만 쓰므로 스케일이 다른 축을 섞을 수 있습니다.

    `cue`(정정·철회 신호 가산)는 뺐습니다. 끌어올린 뒤 쓸 연산이 없습니다.
    `RECENT`·`KIND_LEXICAL` 쿼터도 뺐습니다 — 최근이 축이 되었으니 칸을 예약할 이유가 없습니다.

    **식별자는 별도 축이 아닙니다.** 실측에서 실제 회의 후보의 45%가 식별자를 갖지만 그중
    대부분이 `MVP1`·`LLM` 같은 약어라 단어 축과 겹칩니다. 남는 값은 숫자 표기 정규화
    (`5,000` → `num:5000`) 하나여서 키워드 축의 term 집합에 접어 넣습니다.
    """
    compared = query
    # **CLOSED 를 먼저 거릅니다.** 순위에 넣고 나중에 거르면 그것들이 12칸을 차지한 채
    # 사라져 모델이 보는 후보가 줄어듭니다. 실측: 후보 20(OPEN 10/CLOSED 10)에서 12칸을
    # 골랐는데 모델은 6개만 봤습니다. CLOSED 는 회의가 길수록 쌓이므로 낭비가 커집니다.
    #
    # 어차피 슬롯 enum 으로 가리킬 수 없고, 보여주면 "닫힌 결론은 새 CREATE" 규칙과 만나
    # CREATE 를 부추깁니다. 토큰 예산도 함께 아낍니다.
    candidates = tuple(
        item for item in snapshot.candidates if item.status is not CandidateStatus.CLOSED
    )
    if not candidates:
        return Retrieved((), ())

    ranks: list[dict[int, int]] = [
        _rank(candidates, lambda item: float(item.last_evidence_sequence)),
        _rank(candidates, _keyword_scorer(compared)),
    ]
    channels = [SelectionChannel.RECENCY, SelectionChannel.KEYWORD]
    if vectors is not None and vectors.candidates:
        # **벡터가 있는 후보끼리만 세웁니다.** 후보 임베딩은 cycle 밖에서 도므로 방금 생긴
        # 후보는 아직 벡터가 없는 것이 정상입니다. 그것까지 세우면 0 점이 순위를 받아
        # RRF 점수가 붙고 `SEMANTIC` 으로 표시됩니다 — 재지도 않은 축이 shortlist 를 바꿉니다.
        embedded = tuple(item for item in candidates if item.ordinal in vectors.candidates)
        ranks.append(_rank(embedded, _semantic_scorer(vectors)))
        channels.append(SelectionChannel.SEMANTIC)

    fused = sorted(
        candidates,
        key=lambda item: (
            -sum(_contribution(rank, item.ordinal) for rank in ranks),
            item.ordinal,
        ),
    )
    return _select(fused, ranks, channels, tokenizer, policy)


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


def _keyword_scorer(compared: str) -> Callable[[CandidateHead], float]:
    target_terms = _terms(compared)
    target_grams = _trigrams(_normalized(compared))

    def score(item: CandidateHead) -> float:
        text = _normalized(item.content)
        return max(
            _jaccard(_terms(item.content), target_terms),
            _containment(_trigrams(text), target_grams),
        )

    return score


def _semantic_scorer(vectors: Vectors) -> Callable[[CandidateHead], float]:
    def score(item: CandidateHead) -> float:
        vector = vectors.candidates.get(item.ordinal)
        return _cosine(vectors.query, vector) if vector else 0.0

    return score


def _terms(text: str) -> set[str]:
    """단어와 식별자를 한 집합에 둡니다. `5,000` 과 `5000` 이 같은 token 이 됩니다."""
    return _words(_normalized(text)) | _identifiers(text)


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    size = sqrt(sum(a * a for a in left)) * sqrt(sum(b * b for b in right))
    return dot / size if size else 0.0


def _select(
    fused: list[CandidateHead],
    ranks: list[dict[int, int]],
    channels: list[SelectionChannel],
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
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
    return Retrieved(tuple(selected), tuple(items))


def _normalized(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().split())


def _words(text: str) -> set[str]:
    return set(_WORDS.findall(text))


def _trigrams(text: str) -> set[str]:
    return {text[index : index + 3] for index in range(max(0, len(text) - 2))}


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _containment(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    overlap = len(left & right)
    return max(overlap / len(left), overlap / len(right))


def _identifiers(text: str) -> set[str]:
    occupied: list[tuple[int, int]] = []
    tokens: set[str] = set()
    for match in _ISO_DATE.finditer(text):
        try:
            parsed = date.fromisoformat(match.group())
        except ValueError:
            continue
        occupied.append(match.span())
        tokens.add(f"date:{parsed.isoformat()}")
    for match in _unoccupied(_ASCII_IDENTIFIER.finditer(text), occupied):
        occupied.append(match.span())
        tokens.add(f"id:{match.group().casefold()}")
    for match in _unoccupied(_NUMBER.finditer(text), occupied):
        tokens.add(_number_token(match.group()))
    return tokens


def _unoccupied(
    matches: Iterable[re.Match[str]], occupied: list[tuple[int, int]]
) -> Iterable[re.Match[str]]:
    for match in matches:
        if not any(match.start() < end and start < match.end() for start, end in occupied):
            yield match


def _number_token(raw: str) -> str:
    percent = raw.endswith(("%", "퍼센트"))
    number = raw.removesuffix("퍼센트").removesuffix("%").replace(",", "")
    try:
        value = Decimal(number)
    except InvalidOperation as error:
        raise ValueError(f"숫자 token을 해석할 수 없습니다: {raw}") from error
    if value == 0:
        canonical = "0"
    else:
        canonical = format(value, "f")
        if "." in canonical:
            canonical = canonical.rstrip("0").rstrip(".")
    return f"num:{canonical}{'%' if percent else ''}"
