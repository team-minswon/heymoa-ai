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
from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.shortlist import _identifiers, shortlist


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
        before_sequence=(),
        candidates=candidates,
    )


def _rendered(batch: str = "API 2026-09-01 정정") -> RenderedContext:
    return RenderedContext(window_texts=(), batch_texts=(batch,), line_map=())


def test_recent_kind_lexical_hybrid_순서와_channel이_결정적이다() -> None:
    candidates = tuple(_candidate(i, f"후보 {i}") for i in range(1, 10))
    candidates = tuple(
        replace(candidate, content="API 배포 2026-09-01") if candidate.ordinal == 2 else candidate
        for candidate in candidates
    )
    result = shortlist(_snapshot(candidates), _rendered(), _WordCodec(), ClassificationPolicy())
    assert [(item.ordinal, item.channel) for item in result.items[:4]] == [
        (9, SelectionChannel.RECENT),
        (8, SelectionChannel.RECENT),
        (7, SelectionChannel.RECENT),
        (2, SelectionChannel.KIND_LEXICAL),
    ]


def test_token_예산을_넘는_candidate는_자르지_않고_건너뛴다() -> None:
    candidates = (
        _candidate(1, "하나"),
        _candidate(2, "너무 긴 후보 내용"),
        _candidate(3, "셋"),
    )
    result = shortlist(
        _snapshot(candidates),
        _rendered("배포"),
        _WordCodec(),
        ClassificationPolicy(max_shortlist_tokens=2),
    )
    assert [item.ordinal for item in result.items] == [3, 1]
    assert [head.content for head in result.heads] == ["셋", "하나"]


def test_동점은_last_evidence내림차순_ordinal오름차순이다() -> None:
    candidates = (
        replace(_candidate(1, "API"), last_evidence_sequence=4),
        replace(_candidate(2, "API"), last_evidence_sequence=4),
        replace(_candidate(3, "API"), last_evidence_sequence=5),
        replace(_candidate(4, "API"), last_evidence_sequence=6),
    )
    result = shortlist(
        _snapshot(candidates), _rendered("API"), _WordCodec(), ClassificationPolicy()
    )
    assert [item.ordinal for item in result.items[:4]] == [4, 3, 1, 2]


def test_item_한도는_12개를_넘지_않는다() -> None:
    candidates = tuple(_candidate(i, f"후보 {i}") for i in range(1, 14))
    result = shortlist(_snapshot(candidates), _rendered(), _WordCodec(), ClassificationPolicy())
    assert len(result.items) == 12


def test_identifier는_precedence와_number정규화를_보존한다() -> None:
    assert _identifiers("2026-09-01 API-100 +00100.500 -0 12퍼센트") == {
        "date:2026-09-01",
        "id:api-100",
        "num:100.5",
        "num:0",
        "num:12%",
    }
