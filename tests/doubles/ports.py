"""안쪽이 정의한 인터페이스의 대역. DB도 HTTP도 LLM도 없이 돌립니다.

**하나가 여러 상황을 겸합니다.** 상황마다 클래스를 만들면 같은 대역이 파일마다 조금씩
다르게 생겨서, 어느 테스트가 무엇을 가정하는지 읽을 수 없게 됩니다.
"""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from heymoa.application.dto.live_context import CandidateHead, ClassificationSnapshot
from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.interfaces.context_index import (
    IndexedCandidate,
    ShortlistIndex,
    ShortlistProbe,
)
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt

__all__ = [
    "Archive",
    "Blocking",
    "Measure",
    "Prompts",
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


class Prompts(PromptSource):
    """언제나 같은 지시를 냅니다. `linked`를 주면 Langfuse 링크가 붙은 것처럼 굽니다."""

    def __init__(self, text: str = "지시", linked: object | None = None) -> None:
        self._text = text
        self._linked = linked

    async def resolve(self, name: str) -> ResolvedPrompt:
        return ResolvedPrompt(self._text, self._linked)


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
        self.calls: list[tuple[str, tuple[TranscriptChunk, ...]]] = []

    @property
    def indexed(self) -> bool:
        return bool(self.calls)

    @property
    def note_ids(self) -> list[str]:
        return [note_id for note_id, _ in self.calls]

    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        self.coverage_asked.append((note_id, tuple(segment_ids)))
        return self.live_covered

    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        if self.blocking is not None:
            await self.blocking.block()
        if self.breaks:
            raise ConnectionError("임베딩이 죽었습니다")
        self.calls.append((note_id, tuple(chunks)))

    async def find_similar(self, scope: object, query: str, limit: int) -> list[object]:
        return []


class Archive(AnalysisArchive):
    """보관소입니다. `kept`를 주면 이미 끝난 잡이 됩니다."""

    def __init__(
        self,
        blocking: Blocking | None = None,
        *,
        kept: AnalysisResult | None = None,
        breaks_on_get: bool = False,
    ) -> None:
        self.blocking = blocking
        self.kept = kept
        self.breaks_on_get = breaks_on_get
        self.saved: list[str] = []

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        if self.breaks_on_get:
            raise ConnectionError("DB가 죽었습니다")
        return self.kept

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        if self.blocking is not None:
            await self.blocking.block()
        self.saved.append(analysis_id)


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
    ) -> None:
        self._note = note
        self._notes = notes
        self.breaks = breaks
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


class SnapshotShortlistIndex(ShortlistIndex):
    """snapshot 을 그대로 색인처럼 보이게 합니다. **DB 가 없는 자리를 위한 것입니다.**

    피드가 없으면 색인이 비고, 그러면 신선도 판정이 후보를 전부 빼서 shortlist 가
    통째로 빕니다 — 그 상태로는 선별도 모델 출력도 잴 수 없습니다. 축 점수를 전부 같게
    두므로 순위는 식별자 축과 ordinal 이 정합니다. 신선도 판정 자체는 `test_retrieve.py`,
    실제 세 축은 `test_context_index.py` 가 봅니다.

    cycle 마다 `mirror` 로 지금 snapshot 을 넘깁니다. **회의별로 갈라 담습니다** —
    replay 가 `--concurrency` 로 세션을 겹쳐 돌리는데 한 칸에 담으면 마지막 snapshot 이
    다른 세션의 질의에 답해서 평가가 오염됩니다.
    """

    def __init__(self, candidates: Sequence[CandidateHead] = ()) -> None:
        self.probes: list[ShortlistProbe] = []
        self._by_note: dict[Tsid, tuple[CandidateHead, ...]] = {}
        self._fallback = tuple(candidates)

    def mirror(self, snapshot: ClassificationSnapshot) -> ClassificationSnapshot:
        self._by_note[snapshot.note_id] = snapshot.candidates
        return snapshot

    async def measure(self, probe: ShortlistProbe) -> tuple[IndexedCandidate, ...]:
        self.probes.append(probe)
        return tuple(
            IndexedCandidate(
                candidate_id=head.candidate_id,
                revision=head.revision,
                status=head.status,
                surface=0.0,
                semantic=None,
                last_evidence_sequence=head.last_evidence_sequence,
            )
            for head in self._by_note.get(probe.note_id, self._fallback)
        )


class Stream(TurnStream):
    """턴 스트림입니다. 쓴 것을 `entries` 에 남기고, `cancelled` 에 든 턴은 중지된 것입니다."""

    def __init__(self, *, breaks: bool = False) -> None:
        self.entries: list[tuple[str, str, str]] = []
        self.cancelled: set[str] = set()
        self.breaks = breaks

    async def append(self, turn_id: str, event: str, data: str) -> None:
        if self.breaks:
            raise ConnectionError("Valkey 가 죽었습니다")
        self.entries.append((turn_id, event, data))

    async def is_cancelled(self, turn_id: str) -> bool:
        return turn_id in self.cancelled

    def names(self, turn_id: str) -> list[str]:
        return [event for turn, event, _ in self.entries if turn == turn_id]
