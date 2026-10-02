"""안쪽이 정의한 인터페이스의 대역. DB도 HTTP도 LLM도 없이 돌립니다.

**하나가 여러 상황을 겸합니다.** 상황마다 클래스를 만들면 같은 대역이 파일마다 조금씩
다르게 생겨서, 어느 테스트가 무엇을 가정하는지 읽을 수 없게 됩니다.
"""

import asyncio
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime

from heymoa.application.dto.live import LiveSnapshot, Proposal
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInput
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelations, RefinementReport
from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.application.dto.meeting_analysis.summary import ClusterSet, SummaryResult
from heymoa.application.dto.notes import NoteProposals, NoteSnapshot, SpokenLine, WorkspaceNotes
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.interfaces.deleted_notes import DeletedNotes, NoteDeletion
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.proposal_index import (
    IndexedProposal,
    RelatedProbe,
    ShortlistIndex,
    ShortlistProbe,
)
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.transcript_unit import TranscriptUnit

__all__ = [
    "Blocking",
    "Deleted",
    "EmptyAgendas",
    "EmptyProjects",
    "NoRelations",
    "UnreachableProjects",
    "Measure",
    "Running",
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
        self.calls: list[tuple[str, tuple[TranscriptUnit, ...]]] = []

    @property
    def indexed(self) -> bool:
        return bool(self.calls)

    @property
    def note_ids(self) -> list[str]:
        return [note_id for note_id, _ in self.calls]

    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        self.coverage_asked.append((note_id, tuple(segment_ids)))
        return self.live_covered

    async def reindex(self, note_id: str, chunks: Sequence[TranscriptUnit]) -> None:
        if self.blocking is not None:
            await self.blocking.block()
        if self.breaks:
            raise ConnectionError("임베딩이 죽었습니다")
        self.calls.append((note_id, tuple(chunks)))

    async def find_similar(self, scope: object, query: str, limit: int) -> list[object]:
        return []


class Deleted(DeletedNotes):
    """삭제 표식입니다. 준 note 만 지워진 것으로 답하고, 물어본 것을 남깁니다."""

    def __init__(self, *deleted: Tsid) -> None:
        self._deleted = set(deleted)
        self.checked: list[Tsid] = []

    async def purge(self, deletion: NoteDeletion) -> int:
        raise AssertionError("실시간 lane 은 표식을 새로 세우지 않습니다")

    async def purge_if_deleted(self, note_id: Tsid) -> bool:
        self.checked.append(note_id)
        return note_id in self._deleted

    async def sweep_recent(self, since: datetime) -> Mapping[Tsid, int]:
        raise AssertionError("실시간 lane 은 안전망을 돌리지 않습니다")


class Running(SingleFlight):
    """겹침 판정입니다. `taken`이면 같은 잡이 이미 돌고 있는 상황입니다."""

    def __init__(self, *, taken: bool = False) -> None:
        self._taken = taken

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield not self._taken


class Sources(ContextSource):
    """조회 창구입니다. 무엇을 물었는지만 남깁니다.

    `breaks`면 조회가 실패합니다 — 컨텍스트가 없는 것과 못 읽는 것은 다른 실패 코드입니다.
    """

    def __init__(
        self,
        note: NoteSnapshot | None = None,
        notes: WorkspaceNotes | None = None,
        *,
        breaks: bool = False,
        proposals: Mapping[str, NoteProposals] | None = None,
        lines: Sequence[SpokenLine] = (),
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

    async def note(self, note_id: str) -> NoteSnapshot:
        self.asked.append(note_id)
        if self.breaks or self._note is None:
            raise ContextUnavailableError(f"노트를 못 읽었습니다: {note_id}")
        return self._note

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        self.asked.append(workspace_id)
        if self.breaks or self._notes is None:
            raise ContextUnavailableError(f"목록을 못 읽었습니다: {workspace_id}")
        return self._notes

    async def read_proposals(self, note_id: str) -> NoteProposals:
        self.asked.append(f"proposals:{note_id}")
        if self.breaks or note_id in self._unreadable:
            raise ContextUnavailableError(f"명제를 못 읽었습니다: {note_id}")
        return self._proposals.get(note_id, NoteProposals(note_id))

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLine, ...]:
        self.asked.append(f"lines:{note_id}:{first}-{last}")
        if self.breaks or note_id in self._unreadable:
            raise ContextUnavailableError(f"전사를 못 읽었습니다: {note_id}")
        return tuple(line for line in self._lines if first <= line.sequence <= last)


class SnapshotShortlistIndex(ShortlistIndex):
    """snapshot 을 그대로 색인처럼 보이게 합니다. **DB 가 없는 자리를 위한 것입니다.**

    피드가 없으면 색인이 비고, 그러면 신선도 판정이 후보를 전부 빼서 shortlist 가
    통째로 빕니다 — 그 상태로는 선별도 모델 출력도 잴 수 없습니다. 축 점수를 전부 같게
    두므로 순위는 식별자 축과 스냅샷의 명제 순서가 정합니다. 신선도 판정 자체는 `test_retrieve.py`,
    실제 세 축은 `test_context_index.py` 가 봅니다.

    cycle 마다 `mirror` 로 지금 snapshot 을 넘깁니다. **회의별로 갈라 담습니다** —
    replay 가 `--concurrency` 로 세션을 겹쳐 돌리는데 한 칸에 담으면 마지막 snapshot 이
    다른 세션의 질의에 답해서 평가가 오염됩니다.
    """

    def __init__(self, proposals: Sequence[Proposal] = ()) -> None:
        self.probes: list[ShortlistProbe] = []
        self._by_note: dict[Tsid, tuple[Proposal, ...]] = {}
        self._fallback = tuple(proposals)

    def mirror(self, snapshot: LiveSnapshot) -> LiveSnapshot:
        self._by_note[snapshot.note_id] = snapshot.proposals
        return snapshot

    async def measure_axes(self, probe: ShortlistProbe) -> tuple[IndexedProposal, ...]:
        self.probes.append(probe)
        return self._flat(probe.note_id)

    async def measure_related(
        self, note_id: Tsid, probes: Sequence[RelatedProbe]
    ) -> tuple[tuple[IndexedProposal, ...], ...]:
        return tuple(self._flat(note_id) for _ in probes)

    def _flat(self, note_id: Tsid) -> tuple[IndexedProposal, ...]:
        return tuple(
            IndexedProposal(proposal_id=proposal.id, surface=0.0, semantic=None)
            for proposal in self._by_note.get(note_id, self._fallback)
        )


class Stream(TurnStream):
    """턴 스트림입니다. 쓴 것을 `entries` 에 남기고, `cancelled` 에 든 턴은 중지된 것입니다.

    구현처럼 중지된 턴에는 `append` 가 안 쓰고 거짓입니다. `cancel_checks` 는 따로 물은 횟수입니다.
    """

    def __init__(self, *, breaks: bool = False) -> None:
        self.entries: list[tuple[str, str, str]] = []
        self.cancelled: set[str] = set()
        self.breaks = breaks
        self.cancel_checks = 0

    async def append(self, turn_id: str, event: str, data: str) -> bool:
        if self.breaks:
            raise ConnectionError("Valkey 가 죽었습니다")
        if turn_id in self.cancelled:
            return False
        self.entries.append((turn_id, event, data))
        return True

    async def is_cancelled(self, turn_id: str) -> bool:
        self.cancel_checks += 1
        return turn_id in self.cancelled

    def names(self, turn_id: str) -> list[str]:
        return [event for turn, event, _ in self.entries if turn == turn_id]


def idle_indexing() -> TranscriptIndexingService:
    """부른 기록만 남기는 보조 전사 색인입니다. 회의 분석 실행을 조립하는 테스트가 씁니다."""
    return TranscriptIndexingService(Search(), Measure(), 1000)  # type: ignore[arg-type]


class EmptyProjects:
    """도착 항목이 없는 프로젝트입니다. 프로젝트 대비 모델을 부르지 않고 지나갑니다."""

    async def collect_targets(
        self, reader: KnowledgeReader, inputs: MeetingInput
    ) -> ProjectRelationInput:
        return ProjectRelationInput(inputs, (), (), ())


class UnreachableProjects:
    """프로젝트 대비에 닿지 않아야 하는 검사의 자리 채움입니다. 닿으면 실패합니다."""

    async def collect_targets(
        self, reader: KnowledgeReader, inputs: MeetingInput
    ) -> ProjectRelationInput:
        raise AssertionError("이 검사는 프로젝트 대비에 닿지 않아야 합니다")


class NoRelations:
    """관계 다듬기가 관계 없음으로 끝나는 자리입니다. 호출 하나 없이 빈 보고를 냅니다."""

    async def refine_relations(self, inputs: MeetingInput, run_id: Tsid) -> RefinedRelations:
        return RefinedRelations((), RefinementReport(0, 0, 0, 0, (), 0, (), 0))


class EmptyAgendas:
    """안건이 없는 빈 요약을 냅니다. 요약 자리를 채우기만 하는 검사에 씁니다."""

    async def summarize_agendas(
        self, inputs: MeetingInput, relations: Sequence[MeetingRelation], run_id: Tsid
    ) -> AgendaSummary:
        return AgendaSummary(SummaryResult(ClusterSet(()), None, (), ()), None, (), None, 0)
