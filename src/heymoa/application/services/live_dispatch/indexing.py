"""실시간 cycle 밖에서 색인을 따라잡는 작업입니다.

cycle 은 머리에서 스냅숏 명제를 넣는 것까지만 합니다. 임베딩은 외부 호출이라 잠금 경로에
두지 않고(`persistence.md` 「계산은 hot loop 밖」), 끝난 회의의 마지막 명제는 뒤따를 cycle 이
없어 여기서 넣습니다. 둘 다 DB 만 보고 도는 주기 작업이라 실패해도 다음 주기가 다시 합니다.

관계 단계가 켜져 있으면 끝난 회의의 남은 관계 도착도 여기서 묻습니다. 관계는 성공한 cycle 안에서만
돌아서, 마지막 cycle 이 상한에 밀려 넘긴 도착과 마지막 cycle 에서 선 명제는 이을 cycle 이 없습니다.
다 물은 뒤에야 표시하므로 못 물은 도착은 다음 주기가 잇습니다. 마지막 cycle 의 관계 단계와 같은
명제를 두 번 묻지 않도록 cycle 은 관계까지 마친 뒤 시도를 닫고, 색인 작업은 먼저 표시하고 일합니다.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import anyio

from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deleted_notes import DeletedNotes
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.indexing import LiveIndexProgress, UnindexedNote
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.proposal_index import ProposalIndex
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.application.services.relations.stage import RelationCounts, RelationStage

__all__ = ["EmbeddingCall", "IndexFailure", "IndexTickReport", "LiveIndexService"]


@dataclass(frozen=True, slots=True)
class IndexFailure:
    stage: str
    """`find_unindexed`·`index`·`index_dropped`·`index_blocked`·`find_unembedded`·`embed_blocked` 중 하나입니다."""
    error_type: str
    note_id: Tsid | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingCall:
    """임베딩 호출 하나의 결과입니다. `embedding_timeout_seconds` 가 맞는지 이것으로 봅니다."""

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
    relations: RelationCounts = RelationCounts()
    """끝난 회의에서 따라잡은 관계 도착입니다. `deferred` 는 이번 주기에 다 못 물어 남긴 수입니다."""
    deleted_notes: tuple[Tsid, ...] = ()
    """스냅숏이 404 인데 삭제 표식이 있어 행까지 다시 지운 회의입니다. server 가 지운 노트라 실패가 아닙니다."""

    @property
    def embedded_rows(self) -> int:
        return sum(call.filled for call in self.embeddings)


class LiveIndexService:
    def __init__(
        self,
        runs: LiveRuns,
        progress: LiveIndexProgress,
        index: ProposalIndex,
        *,
        lane: LiveLanePolicy,
        deleted_notes: DeletedNotes,
        relations: RelationStage | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._runs = runs
        self._progress = progress
        self._index = index
        self._lane = lane
        self._deleted = deleted_notes
        self._relations = relations
        self._monotonic = monotonic
        self._embedding_blocked = False
        self._snapshot_blocked = False
        """서버가 스냅숏 요청의 자격 증명을 거절했습니다. 401 은 다시 부르지 않고 재기동을 기다립니다."""
        """임베딩 자격 증명이 거절당했습니다. 재기동이 고쳤다는 신호라 그때까지 안 부릅니다."""

    async def tick(self) -> IndexTickReport:
        started = self._monotonic()
        failures: list[IndexFailure] = []
        deleted: list[Tsid] = []
        indexed, relations = await self._index_ended(failures, deleted)
        embeddings = await self._fill_embeddings(failures)
        return IndexTickReport(
            indexed,
            tuple(failures),
            embeddings,
            self._elapsed_ms(started),
            _sum(relations, deferred=sum(counts.deferred for counts in relations)),
            tuple(deleted),
        )

    def _elapsed_ms(self, started: float) -> int:
        return round((self._monotonic() - started) * 1000)

    async def _index_ended(
        self, failures: list[IndexFailure], deleted: list[Tsid]
    ) -> tuple[int, list[RelationCounts]]:
        """표시한 회의 수와, 회의마다 따라잡은 관계 도착 수입니다."""
        if self._snapshot_blocked:
            return 0, []
        try:
            notes = await self._progress.find_unindexed_notes(self._lane.index_notes_per_tick)
        except Exception as error:  # noqa: BLE001 — 다음 주기가 다시 찾습니다
            failures.append(IndexFailure("find_unindexed", type(error).__name__))
            return 0, []
        indexed = 0
        relations: list[RelationCounts] = []
        for note in notes:
            try:
                counts = await self._index_note(note)
            except (LiveSnapshotStoppedError, LiveContractError) as error:
                if await self._drop(note, error, failures):
                    deleted.append(note.note_id)
            except LiveAuthError as error:
                # 모든 회의에 같은 거절이 옵니다. 표시는 안 해서 재기동 뒤 다시 듭니다.
                self._snapshot_blocked = True
                failures.append(IndexFailure("index_blocked", type(error).__name__, note.note_id))
                break
            except Exception as error:  # noqa: BLE001 — 표시를 안 했으니 다음 주기가 다시 듭니다
                failures.append(IndexFailure("index", type(error).__name__, note.note_id))
            else:
                if counts is None:
                    continue
                relations.append(counts)
                if not counts.deferred:
                    indexed += 1
        return indexed, relations

    async def _drop(
        self, note: UnindexedNote, error: Exception, failures: list[IndexFailure]
    ) -> bool:
        """다시 해도 같은 답인 회의를 대기열에서 뺍니다. 지운 노트였으면 참입니다.

        안 빼면 이런 회의가 앞자리를 차지해 뒤의 끝난 회의가 영영 색인되지 않습니다. 404 에 삭제
        표식이 있으면 표시 대신 그 노트의 행을 다시 지웁니다 (APP-711). 여기서 난 실패는 그 회의
        하나로 접고, 표시를 못 했으니 다음 주기가 다시 듭니다.
        """
        try:
            if isinstance(error, LiveSnapshotStoppedError) and await self._deleted.purge_if_deleted(
                note.note_id
            ):
                return True
            await self._progress.mark_indexed(note.note_id, note.processed_at)
            failures.append(IndexFailure("index_dropped", type(error).__name__, note.note_id))
        except Exception as drop_error:  # noqa: BLE001
            failures.append(IndexFailure("index", type(drop_error).__name__, note.note_id))
        return False

    async def _index_note(self, note: UnindexedNote) -> RelationCounts | None:
        """마지막 배치를 범위로 스냅숏을 읽어 명제 전부를 넣고 남은 관계 도착을 묻습니다.

        앞 맥락은 필요 없습니다. **먼저 표시하고 일합니다** — 표시가 겹침 막이라, 다른 태스크가 먼저
        표시했으면 아무것도 안 하고 `None` 입니다. 관계 도착이 남았거나(`deferred`) 도중에 실패하면
        표시를 되돌려 다음 주기가 다시 듭니다. 되돌리기 전에 프로세스가 죽으면 그 회의의 남은 관계
        따라잡기는 다음 처리 때까지 밀립니다.
        """
        if not await self._progress.mark_indexed(note.note_id, note.processed_at):
            return None
        try:
            snapshot = await self._runs.load_batch_snapshot(
                note.note_id,
                from_sequence=note.boundary_sequence,
                to_sequence=note.boundary_sequence,
            )
            await self._index.upsert_proposals(note.note_id, snapshot.proposals)
            counts = await self._catch_up_relations(snapshot)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self._progress.unmark_indexed(note.note_id, note.processed_at)
            raise
        if counts.deferred:
            await self._progress.unmark_indexed(note.note_id, note.processed_at)
        return counts

    async def _catch_up_relations(self, snapshot: LiveSnapshot) -> RelationCounts:
        """남은 도착이 없을 때까지 관계 단계를 `relation_catchup_rounds` 번까지 돌립니다.

        한 번 돌 때마다 물은 도착이 판정받은 명제로 기록돼 다음 번 도착에서 빠집니다. 이력 쓰기
        실패는 그대로 올려 표시를 막습니다. 판정자 실패는 그 도착의 관계 없음으로 닫혀 진행됩니다.
        """
        if self._relations is None:
            return RelationCounts()
        rounds: list[RelationCounts] = []
        for _ in range(self._lane.relation_catchup_rounds):
            judged = await self._relations.load_judged_propositions(snapshot.note_id)
            cycle = await build_relation_cycle(snapshot, judged, (), self._relations)
            if cycle is None:
                break
            outcome = await self._relations.run(
                cycle, judging_seconds=self._lane.relation_timeout_seconds
            )
            rounds.append(outcome.counts)
            if not outcome.counts.deferred:
                break
        return _sum(rounds, deferred=rounds[-1].deferred if rounds else 0)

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
                # 모든 회의에 같은 거절이 옵니다. 매 주기 다시 묻지 않고 재기동을 기다립니다.
                self._embedding_blocked = True
                failures.append(IndexFailure("embed_blocked", call.error_type, note_id))
                break
        return tuple(calls)

    async def _embed(self, note_id: Tsid) -> EmbeddingCall:
        """한 회의의 임베딩을 상한 안에서 채웁니다. 실패는 다음 주기가 다시 봅니다.

        작업이 취소되면 결과를 안 만들고 그대로 올립니다 — 취소는 성공도 실패도 아닙니다.
        """
        started = self._monotonic()
        try:
            with anyio.fail_after(self._lane.embedding_timeout_seconds):
                fill = await self._index.fill_embeddings(note_id, self._lane.embedding_batch)
        except Exception as error:  # noqa: BLE001 — 자격 증명 실패도 다음 주기가 다시 봅니다
            return EmbeddingCall(
                note_id, self._elapsed_ms(started), error_type=type(error).__name__
            )
        return EmbeddingCall(note_id, self._elapsed_ms(started), fill.filled)


def _sum(counts: Sequence[RelationCounts], *, deferred: int) -> RelationCounts:
    """관계 단계 여러 번의 수를 합칩니다. 남긴 수는 합이 아니라 부르는 쪽이 정합니다."""
    return RelationCounts(
        judged=sum(item.judged for item in counts),
        failed=sum(item.failed for item in counts),
        deferred=deferred,
        questions=sum(item.questions for item in counts),
        truncated_questions=sum(item.truncated_questions for item in counts),
    )
