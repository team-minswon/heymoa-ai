"""회의 중 확정의 입력 읽기: 전사는 이어 읽고, 닫힌 명제와 옛 실시간 안건 명제는 넣지 않습니다."""

from datetime import UTC, datetime

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.services.agendas.live_inputs import TranscriptTexts, load_live_proposals
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.doubles.live_context import FakeLiveRuns, FakeLiveSource

NOTE = new_tsid()
OPEN, CLOSED, AGENDA = new_tsid(), new_tsid(), new_tsid()
AT = datetime(2026, 10, 12, tzinfo=UTC)


class _Source(FakeLiveSource):
    """`after_sequence` 뒤의 발화만 한 쪽에 돌려주는 server 입니다."""

    def __init__(self, last: int) -> None:
        super().__init__()
        self.last = last

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        self.segment_calls.append((note_id, after_sequence))
        segments = tuple(
            CommittedSegmentDto(new_tsid(), s, f"발화 {s}", AT)
            for s in range(after_sequence + 1, self.last + 1)
        )
        return SegmentPageDto(note_id, False, None, segments)


def _proposal(proposal_id: Tsid, kind: ProposalKind, *, closed: bool) -> ProposalDto:
    return ProposalDto(proposal_id, 1, kind, "내용", closed, 1, 2)


SNAPSHOT = LiveSnapshotDto(
    note_id=NOTE,
    meeting_ended=False,
    max_sequence=3,
    boundary_sequence=None,
    from_sequence=3,
    to_sequence=3,
    context_from_sequence=None,
    window=(),
    batch=(UtteranceDto(new_tsid(), 3, "발화 3", None),),
    proposals=(
        _proposal(OPEN, ProposalKind.DECISION, closed=False),
        _proposal(CLOSED, ProposalKind.DECISION, closed=True),
        _proposal(AGENDA, ProposalKind.AGENDA, closed=False),
    ),
)


async def test_두번째_읽기는_기억한_마지막_발화_뒤부터_읽는다() -> None:
    source = _Source(last=3)
    texts = TranscriptTexts(source)
    await texts.load_texts(NOTE, 3)
    source.last = 5
    source.segment_calls.clear()

    await texts.load_texts(NOTE, 5)

    assert source.segment_calls == [(NOTE, 3)]


async def test_이미_읽은_범위면_server_에_묻지_않는다() -> None:
    source = _Source(last=5)
    texts = TranscriptTexts(source)
    await texts.load_texts(NOTE, 5)
    source.segment_calls.clear()

    await texts.load_texts(NOTE, 4)

    assert source.segment_calls == []


async def test_닫힌_명제와_옛_안건_명제는_넣지_않는다() -> None:
    proposals = await load_live_proposals(
        FakeLiveRuns(SNAPSHOT), TranscriptTexts(_Source(last=3)), DueNoteDto(NOTE, 8, 3)
    )

    assert [p.id for p in proposals] == [OPEN]


async def test_명제에_마지막_근거_발화의_본문을_싣는다() -> None:
    proposals = await load_live_proposals(
        FakeLiveRuns(SNAPSHOT), TranscriptTexts(_Source(last=3)), DueNoteDto(NOTE, 8, 3)
    )

    assert proposals[0].evidence_text == "발화 2"


class _Stuck(_Source):
    """`after_sequence` 를 무시하고 늘 같은 발화를 돌려주는 server 입니다."""

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        self.segment_calls.append((note_id, after_sequence))
        return SegmentPageDto(
            note_id, False, None, (CommittedSegmentDto(new_tsid(), 1, "발화 1", AT),)
        )


async def test_앞으로_나아가지_않는_쪽이면_멈춘다() -> None:
    source = _Stuck(last=5)
    await TranscriptTexts(source).load_texts(NOTE, 5)
    assert len(source.segment_calls) == 2
