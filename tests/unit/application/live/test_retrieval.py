"""관련 명제 인출 — 색인이 잰 축을 어떻게 합치고 무엇을 빼는가.

**명제는 snapshot 이 주고 순위는 색인이 냅니다.** 그래서 재료가 명제 전문이 아니라
`ProposalScoreDto` 이고, 색인이 snapshot 보다 낡으면 그 명제는 이번 cycle 에서 빠집니다 —
낡은 content 로 고른 CORRECT 대상은 apply 에서 죽습니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from heymoa.application.dto.live import ModelInputDto, ProposalDto, UtteranceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.search.proposal_index import ProposalScoreDto
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.retrieval import retrieve_proposals
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, SelectionChannel

BATCH = (UtteranceDto(parse_tsid("0K9GVJT2C4Q2K"), 20, "API 2026-09-01 정정", None),)


class _WordCodec(TokenCodec):
    @property
    def version(self) -> str:
        return "word:v1"

    def size_of(self, text: str) -> int:
        return len(text.split())

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        words = text.split()
        suffix = " ".join(words[-limit:])
        return suffix, text.rfind(suffix)


_IDS = (
    "0HZX2K7M9Q4AF",
    "0HZX2K7M9Q4AH",
    "0K9GVJT2C4Q1Z",
    "0K9GVJT2C4Q2A",
    "0K9GVJT2C4Q2B",
    "0K9GVJT2C4Q2C",
    "0K9GVJT2C4Q2D",
    "0K9GVJT2C4Q2E",
    "0K9GVJT2C4Q2F",
    "0K9GVJT2C4Q2G",
    "0K9GVJT2C4Q2H",
    "0K9GVJT2C4Q2J",
    "0K9GVJT2C4Q2K",
)


def _candidate(
    ordinal: int, content: str, *, kind: ProposalKind = ProposalKind.DECISION
) -> ProposalDto:
    return ProposalDto(
        id=parse_tsid(_IDS[ordinal - 1]),
        revision=1,
        kind=kind,
        content=content,
        closed=False,
        created_sequence=ordinal,
        last_evidence_sequence=ordinal,
    )


def _measured(
    head: ProposalDto,
    *,
    surface: float = 0.0,
    semantic: float | None = None,
    revival_place: int | None = None,
) -> ProposalScoreDto:
    return ProposalScoreDto(
        proposal_id=head.id,
        surface=surface,
        semantic=semantic,
        revival_place=revival_place,
    )


@dataclass(frozen=True)
class _Item:
    ordinal: int
    channel: SelectionChannel


@dataclass(frozen=True)
class _Result:
    items: tuple[_Item, ...]
    unindexed: int
    over_budget: int


def _retrieve(
    proposals: tuple[ProposalDto, ...],
    measured: Sequence[ProposalScoreDto],
    codec: _WordCodec,
    policy: ClassificationPolicy,
) -> _Result:
    """인출 결과를 읽기 쉬운 모양(스냅샷 순서 번호·축)으로 되돌립니다. 판정 대상은 순서와 축입니다."""
    out = retrieve_proposals(ModelInputDto((), BATCH, ()), proposals, measured, codec, policy)
    ordinals = {item.id: position for position, item in enumerate(proposals, start=1)}
    return _Result(
        tuple(_Item(ordinals[item.proposal.id], item.channel) for item in out.proposals),
        out.unindexed,
        out.over_budget,
    )


def _nine() -> tuple[ProposalDto, ...]:
    return tuple(_candidate(index, f"후보 {index}") for index in range(1, 10))


def _surface_only(candidates: tuple[ProposalDto, ...]) -> list[ProposalScoreDto]:
    return [
        _measured(head, surface=0.9 if position == 2 else 0.0)
        for position, head in enumerate(candidates, start=1)
    ]


def test_표면형이_높은_후보가_최근_후보보다_앞선다() -> None:
    """두 축이 함께 올립니다. 가중합이 아니라 순위 융합입니다."""
    candidates = _nine()

    result = _retrieve(candidates, _surface_only(candidates), _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items][0] == 2


def test_가장_최근_후보도_상위에_남는다() -> None:
    candidates = _nine()

    result = _retrieve(candidates, _surface_only(candidates), _WordCodec(), ClassificationPolicy())

    assert 9 in [item.ordinal for item in result.items][:4]


def test_channel은_그_후보를_가장_높이_올린_축이다() -> None:
    candidates = _nine()

    result = _retrieve(candidates, _surface_only(candidates), _WordCodec(), ClassificationPolicy())
    channel = {item.ordinal: item.channel for item in result.items}

    assert (channel[2], channel[9]) == (SelectionChannel.SURFACE, SelectionChannel.IDENTIFIER)


def test_임베딩이_하나도_없으면_두_축으로_돕니다() -> None:
    """임베딩은 cycle 밖에서 채워집니다. 아직 없어도 선별이 서야 합니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [_measured(head) for head in candidates]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert {item.channel for item in result.items} <= {
        SelectionChannel.SURFACE,
        SelectionChannel.IDENTIFIER,
    }


def test_의미_축이_질의와_가까운_후보를_올린다() -> None:
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [
        _measured(candidates[0], semantic=0.1),
        _measured(candidates[1], semantic=0.99),
        _measured(candidates[2], semantic=0.1),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert result.items[0].ordinal == 2


def test_임베딩이_아직_없는_후보는_의미_축으로_표시되지_않는다() -> None:
    """그것까지 세우면 재지도 않은 축이 그 후보의 최고 축이 됩니다."""
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "배포 둘"),
        _candidate(3, "배포 셋"),
        _candidate(4, "배포 넷"),
    )
    measured = [
        _measured(candidates[0]),
        _measured(candidates[1], surface=0.5),
        _measured(candidates[2], surface=0.5),
        _measured(candidates[3], surface=0.5, semantic=0.9),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())
    channel = {item.ordinal: item.channel for item in result.items}

    assert channel[1] is not SelectionChannel.SEMANTIC


def test_색인이_모르는_후보도_순위에_섭니다() -> None:
    """검색 축이 없어도 식별자 축은 스냅샷이 실어 옵니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))

    result = _retrieve(candidates, [_measured(candidates[0])], _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1, 2]


def test_후보가_하나도_없으면_모르는_건수도_0입니다() -> None:
    """빈 회의를 색인이 밀린 것으로 세면 지표가 늘 빨갛습니다."""
    result = _retrieve((), [], _WordCodec(), ClassificationPolicy())

    assert result.unindexed == 0


def test_임베딩이_하나만_채워져도_그_축이_섭니다() -> None:
    """의미 축이 한 후보만 재는 것은 채우는 중의 정상 상태입니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [
        _measured(candidates[0], surface=0.5),
        _measured(candidates[1], semantic=0.9),
        _measured(candidates[2], surface=0.5),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert result.items[0].channel is SelectionChannel.SEMANTIC


def test_색인이_모르는_건수를_셉니다() -> None:
    """상시로 뜨면 피드 주기를 줄여야 한다는 신호입니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))

    result = _retrieve(candidates, [_measured(candidates[0])], _WordCodec(), ClassificationPolicy())

    assert result.unindexed == 2


def test_색인이_비어도_shortlist는_섭니다() -> None:
    """백필이 끝나기 전의 상태입니다.

    **여기서 빼면 그 후보를 겨냥할 문법이 사라집니다.** `target` 슬롯 enum 에 없는 후보는
    이을 수가 없어 모델이 CREATE 로 중복을 세웁니다. 검색 축 없이 식별자 축으로 섭니다.
    """
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))

    result = _retrieve(candidates, [], _WordCodec(), ClassificationPolicy())

    assert sorted(item.ordinal for item in result.items) == [1, 2]


def test_CLOSED는_순위에_들어가기_전에_빠집니다() -> None:
    """순위 뒤에 거르면 그것들이 12칸을 차지한 채 사라집니다."""
    candidates = (
        replace(_candidate(1, "하나"), closed=True),
        _candidate(2, "둘"),
    )
    measured = [_measured(head) for head in candidates]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [2]


def test_token_예산을_넘는_candidate는_자르지_않고_건너뛴다() -> None:
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "너무 긴 후보 내용"),
        _candidate(3, "셋"),
    )
    measured = [_measured(head) for head in candidates]

    result = _retrieve(
        candidates,
        measured,
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=2),
    )

    assert 2 not in [item.ordinal for item in result.items]


def test_token_예산에_밀린_명제_수를_센다() -> None:
    """건너뛴 수를 안 세면 슬롯이 왜 비었는지 기록만 보고는 알 수 없습니다."""
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "너무 긴 후보 내용"),
        _candidate(3, "또 하나의 긴 후보 내용"),
    )
    measured = [_measured(head) for head in candidates]

    result = _retrieve(
        candidates,
        measured,
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=2),
    )

    assert result.over_budget == 2


def test_동점은_ordinal_오름차순으로_푼다() -> None:
    candidates = tuple(
        replace(_candidate(index, "API"), last_evidence_sequence=4) for index in range(1, 5)
    )
    measured = [_measured(head, surface=0.5) for head in candidates]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1, 2, 3, 4]


def test_item_한도는_12개를_넘지_않는다() -> None:
    candidates = tuple(_candidate(index, f"후보 {index}") for index in range(1, 14))
    measured = [_measured(head) for head in candidates]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert len(result.items) == 12


def test_비슷한_과거_배치가_낳은_후보를_되살립니다() -> None:
    """**본문이 달라진 후보는 표면형·의미 축에 안 걸립니다.**

    AMEND 로 내용이 바뀌어도 그 후보를 낳은 순간의 전사는 지금 발화와 닮아 있습니다.
    배치 색인이 그 순간을 찾아 후보를 되살립니다.
    """
    candidates = (_candidate(1, "하나"), _candidate(2, "지금과 안 닮은 내용"))
    measured = [
        _measured(candidates[0]),
        _measured(candidates[1], revival_place=1),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert result.items[0].ordinal == 2


def test_되살린_후보는_의미_축으로_보고합니다() -> None:
    """축 이름을 안 늘립니다 — 배치 되살리기는 의미 축의 하위 경로입니다."""
    # 후보 1 이 표면형·식별자를 다 가져가서, 후보 2 가 1 위인 축은 되살리기뿐입니다.
    candidates = (
        replace(_candidate(1, "하나"), last_evidence_sequence=9),
        replace(_candidate(2, "둘"), last_evidence_sequence=1),
    )
    measured = [
        _measured(candidates[0], surface=0.9),
        _measured(candidates[1], revival_place=1),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())
    channel = {item.ordinal: item.channel for item in result.items}

    assert channel[2] is SelectionChannel.SEMANTIC


def test_배치에_안_걸린_후보는_되살리기_순위에_안_섭니다() -> None:
    """재지도 않은 축이 순위를 바꾸면 안 됩니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [
        _measured(candidates[0]),
        _measured(candidates[1], revival_place=2),
        _measured(candidates[2], revival_place=1),
    ]

    result = _retrieve(candidates, measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items][:2] == [3, 2]


def test_슬롯이_차서_못_본_명제는_예산에_밀린_것으로_세지_않는다() -> None:
    """`over_budget` 은 "길어서 빠졌다" 만 셉니다. 슬롯 포화는 자리 수가 이미 말합니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "너무 긴 후보 내용"))
    measured = [_measured(head) for head in candidates]

    result = _retrieve(
        candidates,
        measured,
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=1, max_shortlist_items=1),
    )

    assert result.over_budget == 0


def test_식별자_축을_끄면_선_축이_없는_색인_전_명제는_건너뜁니다() -> None:
    """계측 조건(식별자 가중치 0)에서 색인 전 명제가 선별을 통째로 멈추면 안 됩니다."""
    candidates = _nine()[:2]
    measured = [_measured(candidates[0], surface=0.9)]

    result = _retrieve(
        candidates, measured, _WordCodec(), ClassificationPolicy(identifier_weight=0.0)
    )

    assert [item.ordinal for item in result.items] == [1]
