"""shortlist 선별 — 색인이 잰 세 축을 어떻게 합치고 무엇을 빼는가.

**모양은 snapshot 이 주고 순위는 색인이 냅니다.** 그래서 재료가 후보 전문이 아니라
`IndexedCandidate` 이고, 색인이 snapshot 보다 낡으면 그 후보는 이번 cycle 에서 빠집니다 —
낡은 content 로 고른 CORRECT 대상은 apply 에서 죽습니다.
"""

from dataclasses import replace

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.context_index import IndexedCandidate
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.inputs.retrieve import retrieve


class _WordCodec:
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
    ordinal: int, content: str, *, kind: CandidateKind = CandidateKind.DECISION
) -> CandidateHead:
    return CandidateHead(
        candidate_id=parse_tsid(_IDS[ordinal - 1]),
        ordinal=ordinal,
        revision=1,
        kind=kind,
        status=CandidateStatus.OPEN,
        close_reason=None,
        content=content,
        created_sequence=ordinal,
        last_evidence_sequence=ordinal,
        ai_semantic_revision_count=0,
    )


def _measured(
    head: CandidateHead,
    *,
    surface: float = 0.0,
    semantic: float | None = None,
    revision: int | None = None,
    status: CandidateStatus = CandidateStatus.OPEN,
    revival_place: int | None = None,
) -> IndexedCandidate:
    return IndexedCandidate(
        candidate_id=head.candidate_id,
        revision=head.revision if revision is None else revision,
        status=status,
        surface=surface,
        semantic=semantic,
        last_evidence_sequence=head.last_evidence_sequence,
        revival_place=revival_place,
    )


def _snapshot(candidates: tuple[CandidateHead, ...]) -> ClassificationSnapshot:
    segment = TranscriptSegment(parse_tsid("0K9GVJT2C4Q2K"), 20, "API 2026-09-01 정정")
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=parse_tsid("0HZX2K7M9Q4AF"),
        meeting_ended=False,
        max_sequence=20,
        boundary_sequence=None,
        from_sequence=20,
        to_sequence=20,
        batch=(segment,),
        context_from_sequence=None,
        before_sequence=(),
        candidates=candidates,
    )


def _nine() -> tuple[CandidateHead, ...]:
    return tuple(_candidate(index, f"후보 {index}") for index in range(1, 10))


def _surface_only(candidates: tuple[CandidateHead, ...]) -> list[IndexedCandidate]:
    return [_measured(head, surface=0.9 if head.ordinal == 2 else 0.0) for head in candidates]


def test_표면형이_높은_후보가_최근_후보보다_앞선다() -> None:
    """두 축이 함께 올립니다. 가중합이 아니라 순위 융합입니다."""
    candidates = _nine()

    result = retrieve(
        _snapshot(candidates), _surface_only(candidates), _WordCodec(), ClassificationPolicy()
    )

    assert [item.ordinal for item in result.items][0] == 2


def test_가장_최근_후보도_상위에_남는다() -> None:
    candidates = _nine()

    result = retrieve(
        _snapshot(candidates), _surface_only(candidates), _WordCodec(), ClassificationPolicy()
    )

    assert 9 in [item.ordinal for item in result.items][:4]


def test_channel은_그_후보를_가장_높이_올린_축이다() -> None:
    candidates = _nine()

    result = retrieve(
        _snapshot(candidates), _surface_only(candidates), _WordCodec(), ClassificationPolicy()
    )
    channel = {item.ordinal: item.channel for item in result.items}

    assert (channel[2], channel[9]) == (SelectionChannel.SURFACE, SelectionChannel.IDENTIFIER)


def test_임베딩이_하나도_없으면_두_축으로_돕니다() -> None:
    """임베딩은 cycle 밖에서 채워집니다. 아직 없어도 선별이 서야 합니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [_measured(head) for head in candidates]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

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

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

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

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())
    channel = {item.ordinal: item.channel for item in result.items}

    assert channel[1] is not SelectionChannel.SEMANTIC


def test_색인이_snapshot보다_낡은_후보는_뺍니다() -> None:
    """낡은 content 로 고른 CORRECT 대상은 apply 에서 죽습니다."""
    candidates = (_candidate(1, "하나"), replace(_candidate(2, "둘"), revision=3))
    measured = [_measured(candidates[0]), _measured(candidates[1], revision=2)]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1]


def test_색인이_모르는_후보도_뺍니다() -> None:
    """잴 축이 하나도 없어서 순위를 낼 수 없습니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))

    result = retrieve(
        _snapshot(candidates), [_measured(candidates[0])], _WordCodec(), ClassificationPolicy()
    )

    assert [item.ordinal for item in result.items] == [1]


def test_색인이_snapshot보다_앞선_후보는_안_뺍니다() -> None:
    """**피드가 snapshot 보다 먼저 반영한 것은 정상입니다.**

    둘은 다른 주기로 돕니다. 이것까지 빼면 방금 정정된 후보가 그 cycle 에서 사라지고,
    같은 말이 CREATE 중복으로 새로 섭니다.
    """
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))
    measured = [_measured(candidates[0]), _measured(candidates[1], revision=5)]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1, 2]


def test_색인이_따라잡으면_다음_cycle에_복귀합니다() -> None:
    """빠진 것이 영구가 아니라 한 주기라는 것이 이 판정의 전제입니다."""
    candidates = (_candidate(1, "하나"), replace(_candidate(2, "둘"), revision=3))
    behind = [_measured(candidates[0]), _measured(candidates[1], revision=2)]
    caught_up = [_measured(candidates[0]), _measured(candidates[1], revision=3)]
    snapshot = _snapshot(candidates)

    retrieve(snapshot, behind, _WordCodec(), ClassificationPolicy())
    result = retrieve(snapshot, caught_up, _WordCodec(), ClassificationPolicy())

    assert (result.stale_excluded, [item.ordinal for item in result.items]) == (0, [1, 2])


def test_후보가_하나도_없으면_뺀_건수도_0입니다() -> None:
    """빈 회의를 색인이 밀린 것으로 세면 지표가 늘 빨갛습니다."""
    result = retrieve(_snapshot(()), [], _WordCodec(), ClassificationPolicy())

    assert result.stale_excluded == 0


def test_임베딩이_하나만_채워져도_그_축이_섭니다() -> None:
    """의미 축이 한 후보만 재는 것은 채우는 중의 정상 상태입니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    measured = [
        _measured(candidates[0], surface=0.5),
        _measured(candidates[1], semantic=0.9),
        _measured(candidates[2], surface=0.5),
    ]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert result.items[0].channel is SelectionChannel.SEMANTIC


def test_뺀_건수를_셉니다() -> None:
    """상시로 뜨면 피드 주기를 줄여야 한다는 신호입니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))

    result = retrieve(
        _snapshot(candidates), [_measured(candidates[0])], _WordCodec(), ClassificationPolicy()
    )

    assert result.stale_excluded == 2


def test_색인이_비면_shortlist가_빕니다() -> None:
    """백필이 끝나기 전의 상태입니다. 선별이 좁아질 뿐 틀리지는 않습니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))

    result = retrieve(_snapshot(candidates), [], _WordCodec(), ClassificationPolicy())

    assert (result.items, result.stale_excluded) == ((), 2)


def test_CLOSED는_순위에_들어가기_전에_빠집니다() -> None:
    """순위 뒤에 거르면 그것들이 12칸을 차지한 채 사라집니다."""
    candidates = (
        replace(_candidate(1, "하나"), status=CandidateStatus.CLOSED),
        _candidate(2, "둘"),
    )
    measured = [_measured(head) for head in candidates]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert ([item.ordinal for item in result.items], result.stale_excluded) == ([2], 0)


def test_token_예산을_넘는_candidate는_자르지_않고_건너뛴다() -> None:
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "너무 긴 후보 내용"),
        _candidate(3, "셋"),
    )
    measured = [_measured(head) for head in candidates]

    result = retrieve(
        _snapshot(candidates),
        measured,
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=2),
    )

    assert 2 not in [item.ordinal for item in result.items]


def test_동점은_ordinal_오름차순으로_푼다() -> None:
    candidates = tuple(
        replace(_candidate(index, "API"), last_evidence_sequence=4) for index in range(1, 5)
    )
    measured = [_measured(head, surface=0.5) for head in candidates]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1, 2, 3, 4]


def test_item_한도는_12개를_넘지_않는다() -> None:
    candidates = tuple(_candidate(index, f"후보 {index}") for index in range(1, 14))
    measured = [_measured(head) for head in candidates]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert len(result.items) == 12


def test_색인이_CLOSED로_아는_후보는_shortlist에서_뺍니다() -> None:
    """snapshot 이 아직 OPEN 으로 실어도 server 는 이미 닫았습니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))
    measured = [
        _measured(candidates[0]),
        _measured(candidates[1], revision=2, status=CandidateStatus.CLOSED),
    ]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1]


def test_색인이_앞선_것을_밀린_것으로_세지_않습니다() -> None:
    """**처방이 정반대입니다.**

    `stale_excluded` 는 "피드가 뒤처졌으니 주기를 줄여라" 는 신호입니다. 색인이 오히려
    앞서서 뺀 후보를 여기 세면, 멀쩡한 lane 을 두고 주기만 깎게 됩니다.
    """
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"))
    measured = [
        _measured(candidates[0]),
        _measured(candidates[1], revision=2, status=CandidateStatus.CLOSED),
    ]

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert result.stale_excluded == 0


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

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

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

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())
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

    result = retrieve(_snapshot(candidates), measured, _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items][:2] == [3, 2]
