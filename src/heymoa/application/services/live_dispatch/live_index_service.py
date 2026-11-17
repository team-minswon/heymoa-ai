"""실시간 cycle 밖에서 색인을 따라잡습니다. 임베딩을 채우고, 끝난 회의의 마지막 명제를 넣습니다."""

import time
from collections.abc import Callable
from dataclasses import dataclass

import anyio

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deletion.deleted_notes import DeletedNoteRepository
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.indexing import LiveIndexRepository, UnindexedNoteDto
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.search.proposal_index import ProposalIndexWriter
from heymoa.application.policies.runtime import LiveLanePolicy

__all__ = ["EmbeddingCall", "IndexFailure", "IndexTickReport", "LiveIndexService"]


@dataclass(frozen=True, slots=True)
class IndexFailure:
    stage: str
    """`find_unindexed`·`index`·`index_dropped`·`index_blocked`·`find_unembedded`·`embed_blocked` 중 하나입니다."""
    error_type: str
    note_id: Tsid | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingCall:
    """임베딩 호출 하나의 결과입니다."""

    note_id: Tsid
    elapsed_ms: int
    filled: int = 0
    error_type: str | None = None
    """실패했으면 그 유형입니다. 상한을 넘으면 `TimeoutError` 입니다."""


@dataclass(frozen=True, slots=True)
class IndexTickReport:
    indexed_notes: int = 0
    failures: tuple[IndexFailure, ...] = ()
    embeddings: tuple[EmbeddingCall, ...] = ()
    elapsed_ms: int = 0
    deleted_notes: tuple[Tsid, ...] = ()
    """스냅숏이 404 인데 삭제 표식이 있어 행까지 다시 지운 회의입니다. server 가 지운 노트라 실패가 아닙니다."""

    @property
    def embedded_rows(self) -> int:
        return sum(call.filled for call in self.embeddings)


class LiveIndexService:
    def __init__(
        self,
        runs: LiveRuns,
        progress: LiveIndexRepository,
        index: ProposalIndexWriter,
        *,
        lane: LiveLanePolicy,
        deleted_notes: DeletedNoteRepository,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._runs = runs
        self._progress = progress
        self._index = index
        self._lane = lane
        self._deleted = deleted_notes
        self._monotonic = monotonic
        self._embedding_blocked = False
        self._snapshot_blocked = False
        """서버가 스냅숏 요청의 자격 증명을 거절했습니다. 401 은 다시 부르지 않고 재기동을 기다립니다."""
        """임베딩 자격 증명이 거절당했습니다. 재기동이 고쳤다는 신호라 그때까지 안 부릅니다."""

    async def tick(self) -> IndexTickReport:
        started = self._monotonic()
        failures: list[IndexFailure] = []
        deleted: list[Tsid] = []
        indexed = await self._index_ended(failures, deleted)
        embeddings = await self._fill_embeddings(failures)
        return IndexTickReport(
            indexed, tuple(failures), embeddings, self._elapsed_ms(started), tuple(deleted)
        )

    def _elapsed_ms(self, started: float) -> int:
        return round((self._monotonic() - started) * 1000)

    async def _index_ended(self, failures: list[IndexFailure], deleted: list[Tsid]) -> int:
        """끝난 회의의 마지막 명제를 색인에 넣습니다.

        Returns:
            표시한 회의 수입니다.
        """
        if self._snapshot_blocked:
            return 0
        try:
            notes = await self._progress.find_unindexed_notes(self._lane.index_notes_per_tick)
        except Exception as error:  # noqa: BLE001
            failures.append(IndexFailure("find_unindexed", type(error).__name__))
            return 0
        indexed = 0
        for note in notes:
            try:
                await self._index_note(note)
            except (LiveSnapshotStoppedError, LiveContractError) as error:
                if await self._drop(note, error, failures):
                    deleted.append(note.note_id)
            except LiveAuthError as error:
                self._snapshot_blocked = True
                failures.append(IndexFailure("index_blocked", type(error).__name__, note.note_id))
                break
            except Exception as error:  # noqa: BLE001
                failures.append(IndexFailure("index", type(error).__name__, note.note_id))
            else:
                indexed += 1
        return indexed

    async def _drop(
        self, note: UnindexedNoteDto, error: Exception, failures: list[IndexFailure]
    ) -> bool:
        """다시 해도 같은 답인 회의를 대기열에서 뺍니다. 404 에 삭제 표식이 있으면 그 노트의 행을 지웁니다.

        Returns:
            지운 노트였으면 True 입니다.
        """
        try:
            if isinstance(error, LiveSnapshotStoppedError) and await self._deleted.delete_if_marked(
                note.note_id
            ):
                return True
            await self._progress.update_indexed_at(note.note_id, note.processed_at)
            failures.append(IndexFailure("index_dropped", type(error).__name__, note.note_id))
        except Exception as drop_error:  # noqa: BLE001
            failures.append(IndexFailure("index", type(drop_error).__name__, note.note_id))
        return False

    async def _index_note(self, note: UnindexedNoteDto) -> None:
        """마지막 배치를 범위로 스냅숏을 읽어 명제 전부를 넣고, 다 넣은 뒤에 표시합니다."""
        snapshot = await self._runs.load_batch_snapshot(
            note.note_id,
            from_sequence=note.boundary_sequence,
            to_sequence=note.boundary_sequence,
        )
        await self._index.upsert_all(note.note_id, snapshot.proposals)
        await self._progress.update_indexed_at(note.note_id, note.processed_at)

    async def _fill_embeddings(self, failures: list[IndexFailure]) -> tuple[EmbeddingCall, ...]:
        if self._embedding_blocked:
            return ()
        try:
            notes = await self._index.find_unembedded_notes(self._lane.index_notes_per_tick)
        except Exception as error:  # noqa: BLE001
            failures.append(IndexFailure("find_unembedded", type(error).__name__))
            return ()
        calls: list[EmbeddingCall] = []
        for note_id in notes:
            call = await self._embed(note_id)
            calls.append(call)
            if call.error_type == LiveAuthError.__name__:
                self._embedding_blocked = True
                failures.append(IndexFailure("embed_blocked", call.error_type, note_id))
                break
        return tuple(calls)

    async def _embed(self, note_id: Tsid) -> EmbeddingCall:
        """한 회의의 임베딩을 상한 안에서 채웁니다. 취소되면 결과를 만들지 않고 그대로 올립니다."""
        started = self._monotonic()
        try:
            with anyio.fail_after(self._lane.embedding_timeout_seconds):
                fill = await self._index.update_embeddings(note_id, self._lane.embedding_batch)
        except Exception as error:  # noqa: BLE001
            return EmbeddingCall(
                note_id, self._elapsed_ms(started), error_type=type(error).__name__
            )
        return EmbeddingCall(note_id, self._elapsed_ms(started), fill.filled)
