"""안쪽이 정의한 인터페이스의 대역. DB도 HTTP도 LLM도 없이 돌립니다.

**하나가 여러 상황을 겸합니다.** 상황마다 클래스를 만들면 같은 대역이 파일마다 조금씩
다르게 생겨서, 어느 테스트가 무엇을 가정하는지 읽을 수 없게 됩니다.
"""

import asyncio
from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from datetime import datetime

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    ProposalTimeline,
    SettledAgendas,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.application.interfaces.chat.turn_stream import CancelNotice, TurnStream
from heymoa.application.interfaces.deletion.deleted_notes import (
    DeletedNoteRepository,
    NoteDeletionDto,
)
from heymoa.application.interfaces.search.proposal_index import (
    ProposalIndexReader,
    ProposalScoreDto,
    RelatedQueryDto,
    ShortlistQueryDto,
)
from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo

__all__ = [
    "Blocking",
    "Deleted",
    "EmptyAgendas",
    "NO_AGENDAS",
    "EmptyProjects",
    "UnreachableProjects",
    "Measure",
    "Search",
    "Sources",
    "Stream",
]


class Blocking:
    """멈춘 협력자입니다. 부르면 깨울 때까지 돌아오지 않습니다.

    **멈추는 것과 실패하는 것은 다릅니다.** 실패를 삼키는 것만으로는 "요약이 끝났는데
    맡긴 쪽 Job이 계속 기다린다"를 못 잡습니다.
    """

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def block(self) -> None:
        self.entered.set()
        await self.release.wait()


class Measure:
    """글자 수로 셉니다. 실제 토큰 계산은 `TiktokenMeasure`가 갖습니다."""

    def size_of(self, text: str) -> int:
        return len(text)


class Search:
    """색인과 검색 창구입니다. 부른 기록만 남깁니다."""

    def __init__(self, blocking: Blocking | None = None, *, breaks: bool = False) -> None:
        self.blocking = blocking
        self.breaks = breaks
        self.live_covered = False
        """참이면 실시간 단위가 전사를 전부 덮은 회의입니다 — 커터가 안 돕니다."""
        self.coverage_asked: list[tuple[str, tuple[str, ...]]] = []
        self.calls: list[tuple[str, tuple[TranscriptUnitVo, ...]]] = []

    @property
    def indexed(self) -> bool:
        return bool(self.calls)

    @property
    def note_ids(self) -> list[str]:
        return [note_id for note_id, _ in self.calls]

    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        self.coverage_asked.append((note_id, tuple(segment_ids)))
        return self.live_covered

    async def replace_all(self, note_id: str, chunks: Sequence[TranscriptUnitVo]) -> None:
        if self.blocking is not None:
            await self.blocking.block()
        if self.breaks:
            raise ConnectionError("임베딩이 죽었습니다")
        self.calls.append((note_id, tuple(chunks)))

    async def find_similar(self, scope: object, query: str, limit: int) -> list[object]:
        return []


class Deleted(DeletedNoteRepository):
    """삭제 표식입니다. 준 note 만 지워진 것으로 답하고, 물어본 것을 남깁니다."""

    def __init__(self, *deleted: Tsid) -> None:
        self._deleted = set(deleted)
        self.checked: list[Tsid] = []

    async def delete_by_note(self, deletion: NoteDeletionDto) -> int:
        raise AssertionError("실시간 lane 은 표식을 새로 세우지 않습니다")

    async def delete_if_marked(self, note_id: Tsid) -> bool:
        self.checked.append(note_id)
        return note_id in self._deleted

    async def delete_recently_marked(self, since: datetime) -> Mapping[Tsid, int]:
        raise AssertionError("실시간 lane 은 안전망을 돌리지 않습니다")


class Sources(ContextSource):
    """조회 창구입니다. 무엇을 물었는지만 남깁니다.

    `breaks`면 조회가 실패합니다 — 컨텍스트가 없는 것과 못 읽는 것은 다른 실패 코드입니다.
    """

    def __init__(
        self,
        note: NoteSnapshotDto | None = None,
        notes: WorkspaceNotesDto | None = None,
        *,
        breaks: bool = False,
        proposals: Mapping[str, NoteProposalsDto] | None = None,
        lines: Sequence[SpokenLineDto] = (),
        unreadable: Sequence[str] = (),
    ) -> None:
        self._note = note
        self._notes = notes
        self.breaks = breaks
        self._proposals = proposals or {}
        """회의마다의 명제입니다. 없는 회의는 실시간 lane 이 안 돈 회의처럼 비어 있습니다."""
        self._lines = tuple(lines)
        """전사 구간 조회가 좌표로 골라 줄 전사입니다."""
        self._unreadable = frozenset(unreadable)
        """명제와 전사 구간만 못 읽는 회의입니다. 목록과 노트는 읽힙니다."""
        self.asked: list[str] = []

    async def note(self, note_id: str) -> NoteSnapshotDto:
        self.asked.append(note_id)
        if self.breaks or self._note is None:
            raise ContextUnavailableError(f"노트를 못 읽었습니다: {note_id}")
        return self._note

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        self.asked.append(workspace_id)
        if self.breaks or self._notes is None:
            raise ContextUnavailableError(f"목록을 못 읽었습니다: {workspace_id}")
        return self._notes

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        self.asked.append(f"summary:{note_id}")
        if self.breaks or self._note is None:
            raise ContextUnavailableError(f"요약을 못 읽었습니다: {note_id}")
        return self._note.summary

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        self.asked.append(f"speakers:{note_id}")
        if (
            self.breaks
            or self._note is None
            or any(line.speaker_assigned is None for line in self._note.lines)
        ):
            raise ContextUnavailableError("화자 현황을 못 읽었습니다")
        return len({line.speaker for line in self._note.lines if not line.speaker_assigned})

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        self.asked.append(f"recent:{note_id}")
        if self.breaks or self._note is None or note_id in self._unreadable:
            raise ContextUnavailableError("최근 발언을 못 읽었습니다")
        return self._note.lines[-limit:]

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        self.asked.append(f"proposals:{note_id}")
        if self.breaks or note_id in self._unreadable:
            raise ContextUnavailableError(f"명제를 못 읽었습니다: {note_id}")
        return self._proposals.get(note_id, NoteProposalsDto(note_id))

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        self.asked.append(f"lines:{note_id}:{first}-{last}")
        if self.breaks or note_id in self._unreadable:
            raise ContextUnavailableError(f"전사를 못 읽었습니다: {note_id}")
        return tuple(line for line in self._lines if first <= line.sequence <= last)


class SnapshotShortlistIndex(ProposalIndexReader):
    """snapshot 을 그대로 색인처럼 보이게 합니다. **DB 가 없는 자리를 위한 것입니다.**

    피드가 없으면 색인이 비고, 그러면 신선도 판정이 후보를 전부 빼서 shortlist 가
    통째로 빕니다 — 그 상태로는 선별도 모델 출력도 잴 수 없습니다. 축 점수를 전부 같게
    두므로 순위는 식별자 축과 스냅샷의 명제 순서가 정합니다. 신선도 판정 자체는 `test_retrieve.py`,
    실제 세 축은 `test_context_index.py` 가 봅니다.

    cycle 마다 `mirror` 로 지금 snapshot 을 넘깁니다. **회의별로 갈라 담습니다** —
    replay 가 `--concurrency` 로 세션을 겹쳐 돌리는데 한 칸에 담으면 마지막 snapshot 이
    다른 세션의 질의에 답해서 평가가 오염됩니다.
    """

    def __init__(self, proposals: Sequence[ProposalDto] = ()) -> None:
        self.probes: list[ShortlistQueryDto] = []
        self._by_note: dict[Tsid, tuple[ProposalDto, ...]] = {}
        self._fallback = tuple(proposals)

    def mirror(self, snapshot: LiveSnapshotDto) -> LiveSnapshotDto:
        self._by_note[snapshot.note_id] = snapshot.proposals
        return snapshot

    async def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        self.probes.append(probe)
        return self._flat(probe.note_id)

    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        return tuple(self._flat(note_id) for _ in probes)

    def _flat(self, note_id: Tsid) -> tuple[ProposalScoreDto, ...]:
        return tuple(
            ProposalScoreDto(proposal_id=proposal.id, surface=0.0, semantic=None)
            for proposal in self._by_note.get(note_id, self._fallback)
        )


class Stream(TurnStream):
    """턴 스트림입니다. 쓴 것을 `entries` 에 남기고, `cancelled` 에 든 턴은 중지된 것입니다.

    구현처럼 중지된 턴에는 `append` 가 안 쓰고 거짓입니다. `cancel_checks` 는 키를 따로 물은 횟수입니다.
    `notify(turn_id)` 는 server 의 알림입니다. 알림을 주지 않고 `cancelled` 에만 넣으면 유실된 알림입니다.
    `drop_listener()` 는 구독 연결을 끊고, `listens` 는 구독을 연 횟수입니다.
    """

    def __init__(self, *, breaks: bool = False) -> None:
        self.entries: list[tuple[str, str, str]] = []
        self.cancelled: set[str] = set()
        self.breaks = breaks
        self.cancel_checks = 0
        self.listens = 0
        self._notices: asyncio.Queue[CancelNotice | None] = asyncio.Queue()
        self.listening = asyncio.Event()

    async def append(self, turn_id: str, event: str, data: str) -> bool:
        if self.breaks:
            raise ConnectionError("Valkey 가 죽었습니다")
        if turn_id in self.cancelled:
            return False
        self.entries.append((turn_id, event, data))
        return True

    async def cancelled_among(self, turn_ids: Collection[str]) -> Mapping[str, int | None]:
        self.cancel_checks += 1
        return {turn_id: None for turn_id in turn_ids if turn_id in self.cancelled}

    async def cancel_notices(self) -> AsyncGenerator[CancelNotice, None]:
        self.listens += 1
        self.listening.set()
        while True:
            notice = await self._notices.get()
            if notice is None:
                self.listening.clear()
                raise ConnectionError("구독 연결이 끊겼습니다")
            yield notice

    def notify(self, turn_id: str, cancelled_at_ms: int | None = None) -> None:
        """키를 세우고 알립니다. server 처럼 키가 먼저입니다."""
        self.cancelled.add(turn_id)
        self._notices.put_nowait(CancelNotice(turn_id, cancelled_at_ms))

    def drop_listener(self) -> None:
        self._notices.put_nowait(None)

    def names(self, turn_id: str) -> list[str]:
        return [event for turn, event, _ in self.entries if turn == turn_id]


def idle_indexing() -> TranscriptIndexingService:
    """부른 기록만 남기는 보조 전사 색인입니다. 회의 분석 실행을 조립하는 테스트가 씁니다."""
    return TranscriptIndexingService(Search(), Measure(), 1000)  # type: ignore[arg-type]


class EmptyProjects:
    """도착 항목이 없는 프로젝트입니다. 프로젝트 대비 모델을 부르지 않고 지나갑니다."""

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        return ProjectRelationInputDto(inputs, (), (), ())


class UnreachableProjects:
    """프로젝트 대비에 닿지 않아야 하는 검사의 자리 채움입니다. 닿으면 실패합니다."""

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        raise AssertionError("이 검사는 프로젝트 대비에 닿지 않아야 합니다")


NO_AGENDAS = SettledAgendas(Agendas((), {}, ProposalTimeline((), {})), None, 0)
"""안건이 하나도 없는 확정 결과입니다."""


class EmptyAgendas:
    """안건이 없는 빈 요약을 냅니다. 요약 자리를 채우기만 하는 검사에 씁니다."""

    async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
        return NO_AGENDAS

    async def load_agendas(self, inputs: MeetingInputDto) -> SettledAgendas:
        return NO_AGENDAS

    async def summarize_agendas(
        self, inputs: MeetingInputDto, run_id: Tsid, settled: SettledAgendas | None = None
    ) -> AgendaSummaryDto:
        return AgendaSummaryDto(SummaryResultDto(None, (), ()), None, (), None, 0)
