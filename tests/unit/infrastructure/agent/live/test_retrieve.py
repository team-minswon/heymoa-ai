from dataclasses import replace

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.inputs.retrieve import Vectors, _identifiers, retrieve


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


def _query(text: str = "API 2026-09-01 정정") -> str:
    """질의는 detect 가 뽑은 명제입니다. raw 전사가 아닙니다."""
    return text


def test_세_축의_순위를_RRF로_합친다() -> None:
    """가중합이 아니라 순위 융합입니다.

    이전 구현은 `0.35·lexical + 0.35·containment + 0.20·identifier + 0.10·cue` 였습니다.
    상수 넷을 검증한 적이 없고 앞 두 항이 상관돼 같은 축을 두 번 셌습니다.
    """
    candidates = tuple(_candidate(i, f"후보 {i}") for i in range(1, 10))
    candidates = tuple(
        replace(candidate, content="API 배포 2026-09-01") if candidate.ordinal == 2 else candidate
        for candidate in candidates
    )

    result = retrieve(_snapshot(candidates), _query(), _WordCodec(), ClassificationPolicy())

    ordinals = [item.ordinal for item in result.items]
    assert ordinals[0] == 2, "키워드가 맞는 후보가 최근 셋보다 앞선다 — 두 축이 함께 올린다"
    assert 9 in ordinals[:4], "가장 최근 후보도 상위에 남는다"
    assert set(ordinals) == {item.ordinal for item in candidates}


def test_channel은_그_후보를_가장_높이_올린_축이다() -> None:
    candidates = tuple(_candidate(i, f"후보 {i}") for i in range(1, 10))
    candidates = tuple(
        replace(candidate, content="API 배포 2026-09-01") if candidate.ordinal == 2 else candidate
        for candidate in candidates
    )

    result = retrieve(_snapshot(candidates), _query(), _WordCodec(), ClassificationPolicy())
    channel = {item.ordinal: item.channel for item in result.items}

    assert channel[2] is SelectionChannel.KEYWORD
    assert channel[9] is SelectionChannel.RECENCY


def test_의미_축은_벡터가_있을_때만_돈다() -> None:
    """임베딩이 실패해도 두 축으로 계속 돕니다. 한 축이 빠지는 것이 cycle 실패보다 낫습니다."""
    candidates = (_candidate(1, "하나"), _candidate(2, "둘"), _candidate(3, "셋"))
    snapshot, query = _snapshot(candidates), _query("배포")

    without = retrieve(snapshot, query, _WordCodec(), ClassificationPolicy())
    with_vectors = retrieve(
        snapshot,
        query,
        _WordCodec(),
        ClassificationPolicy(),
        Vectors(query=(1.0, 0.0), candidates={1: (0.0, 1.0), 2: (1.0, 0.0), 3: (0.0, 1.0)}),
    )

    assert {item.channel for item in without.items} <= {
        SelectionChannel.RECENCY,
        SelectionChannel.KEYWORD,
    }
    assert with_vectors.items[0].ordinal == 2, "질의와 같은 방향인 후보가 의미 축에서 1위다"
    assert any(item.channel is SelectionChannel.SEMANTIC for item in with_vectors.items)


def test_벡터가_아직_없는_후보는_의미_축으로_표시되지_않는다() -> None:
    """**후보 임베딩은 cycle 밖에서 돕니다.** 방금 생긴 후보에 벡터가 없는 것이 정상 상태입니다.

    그것까지 세우면 0점이 순위를 받습니다. 여기서 후보 1은 최근도 키워드도 꼴찌라, 가짜
    의미 순위가 그 후보의 최고 축이 되어 `SEMANTIC` 으로 표시됩니다 — 재지도 않은 축입니다.
    """
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "배포 둘"),
        _candidate(3, "배포 셋"),
        _candidate(4, "배포 넷"),
    )
    warming = Vectors(query=(1.0, 0.0), candidates={4: (1.0, 0.0)})

    found = retrieve(
        _snapshot(candidates), _query("배포"), _WordCodec(), ClassificationPolicy(), warming
    )

    channel = {item.ordinal: item.channel for item in found.items}

    assert channel[1] is not SelectionChannel.SEMANTIC


def test_token_예산을_넘는_candidate는_자르지_않고_건너뛴다() -> None:
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "너무 긴 후보 내용"),
        _candidate(3, "셋"),
    )

    result = retrieve(
        _snapshot(candidates),
        _query("배포"),
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=2),
    )

    assert 2 not in [item.ordinal for item in result.items], "긴 후보는 건너뛴다"
    assert all(len(head.content.split()) <= 2 for head in result.heads)


def test_동점은_ordinal_오름차순으로_푼다() -> None:
    candidates = tuple(replace(_candidate(i, "API"), last_evidence_sequence=4) for i in range(1, 5))

    result = retrieve(_snapshot(candidates), _query("API"), _WordCodec(), ClassificationPolicy())

    assert [item.ordinal for item in result.items] == [1, 2, 3, 4]


def test_item_한도는_12개를_넘지_않는다() -> None:
    candidates = tuple(_candidate(i, f"후보 {i}") for i in range(1, 14))
    result = retrieve(_snapshot(candidates), _query(), _WordCodec(), ClassificationPolicy())
    assert len(result.items) == 12


def test_identifier는_precedence와_number정규화를_보존한다() -> None:
    assert _identifiers("2026-09-01 API-100 +00100.500 -0 12퍼센트") == {
        "date:2026-09-01",
        "id:api-100",
        "num:100.5",
        "num:0",
        "num:12%",
    }
