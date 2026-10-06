"""시도 로그와 진행 상태의 메모리 대역입니다. 규칙은 domain 을 부르고 여기서 복사하지 않습니다."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.indexing import LiveIndexRepository, UnindexedNoteDto
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.relations import (
    RelationClaimRepository,
    RelationQueueRepository,
    UnjudgedNoteDto,
)
from heymoa.domain.value_objects.live_dispatch import (
    AttemptStatus,
    LaneStatus,
    counts_as_delivery,
    is_waiting,
    next_watermark,
)

_LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


class FakeLiveProgresses(
    LiveProgressRepository, LiveIndexRepository, RelationQueueRepository, RelationClaimRepository
):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgressDto] | None = None,
        attempts: dict[Tsid, AttemptDto] | None = None,
        *,
        now: datetime | None = None,
    ) -> None:
        self.now = now or datetime.now(UTC)
        """pending 이 '다시 들 때가 된 대기 칸'을 가를 시각입니다."""
        self.progress = dict(progress or {})
        self.log: list[AttemptDto] = []
        self.relayed: dict[Tsid, datetime] = {}
        self.relays = 0
        self.processed_at: dict[Tsid, datetime] = {}
        self.indexed_at: dict[Tsid, datetime] = {}
        self.relation_judged: dict[Tsid, set[str]] = {}
        self.relation_leases: dict[Tsid, Tsid] = {}
        """회의 → 관계 담당을 쥔 쪽입니다. 대역은 만료를 보지 않습니다."""
        self.indexed_open: dict[Tsid, set[str]] = {}
        """색인이 열렸다고 아는 명제입니다. 저장소에서는 `candidate_index` 가 이 자리입니다."""
        self.relation_marks: dict[Tsid, int] = {}
        """판정 대기 번호입니다. 적지 않은 회의는 한 번 표시된 것으로 봅니다."""
        self.relation_drained: dict[Tsid, int] = {}
        self.deferred: list[Tsid] = []
        """판정 대기 순서를 뒤로 미룬 회의입니다."""
        for note_id, attempt in (attempts or {}).items():
            if note_id != attempt.note_id or attempt.status is not AttemptStatus.STARTED:
                raise ValueError("attempt fixture 는 그 note 의 STARTED 시도여야 합니다")
            # 넘겨받은 열린 시도는 죽은 태스크가 남긴 것입니다. 시작 시각을 모르면 아주 오래전으로 둡니다.
            self.log.append(
                attempt if attempt.started_at else replace(attempt, started_at=_LONG_AGO)
            )
            self.progress.setdefault(note_id, LiveProgressDto(note_id, 0, None))

    async def find_by_note_id(self, note_id: Tsid) -> LiveProgressDto | None:
        return self.progress.get(note_id)

    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        return LiveNoteStateDto(
            self.progress.get(note_id),
            self.open_attempt(note_id),
            self._has_waiting(note_id),
            self._next_waiting_at(note_id),
        )

    async def find_states_by_note_ids(
        self, note_ids: Sequence[Tsid]
    ) -> dict[Tsid, LiveNoteStateDto]:
        return {
            note_id: LiveNoteStateDto(
                self.progress[note_id],
                self.open_attempt(note_id),
                self._has_waiting(note_id),
                self._next_waiting_at(note_id),
            )
            for note_id in note_ids
            if note_id in self.progress
        }

    async def find_pending_note_ids(self) -> tuple[Tsid, ...]:
        pending = (
            note_id
            for note_id, progress in self.progress.items()
            if progress.lane_status is LaneStatus.ACTIVE
            and (
                self.open_attempt(note_id) is not None
                or self._has_waiting(note_id)
                or progress.boundary_sequence is None
                or progress.watermark_sequence < progress.boundary_sequence
            )
        )
        return tuple(sorted(pending, key=str))

    async def update_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto:
        if boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        current = self.progress.get(note_id)
        if current is not None and (
            current.boundary_sequence not in (None, boundary_sequence)
            or current.watermark_sequence > boundary_sequence
        ):
            raise ValueError("종료 경계를 저장할 수 없습니다")
        saved = replace(
            current or LiveProgressDto(note_id, 0, None), boundary_sequence=boundary_sequence
        )
        self.progress[note_id] = saved
        return saved

    async def update_lane_blocked(
        self, note_id: Tsid, *, status: LaneStatus, failure: str
    ) -> LiveProgressDto:
        if status is LaneStatus.ACTIVE or not failure:
            raise ValueError("차단 상태와 실패 원인이 필요합니다")
        current = self.progress.get(note_id, LiveProgressDto(note_id, 0, None))
        blocked = replace(current, lane_status=status, lane_failure=failure)
        self.progress[note_id] = blocked
        return blocked

    async def update_lane_idle(self, note_id: Tsid, watermark_sequence: int, failure: str) -> bool:
        current = self.progress.get(note_id)
        if (
            current is None
            or current.lane_status is not LaneStatus.ACTIVE
            or current.watermark_sequence != watermark_sequence
            or current.boundary_sequence is not None
        ):
            return False
        self.progress[note_id] = replace(
            current, lane_status=LaneStatus.STOPPED_IDLE, lane_failure=failure
        )
        return True

    async def update_lane_active(self, note_id: Tsid) -> LiveProgressDto:
        current = self.progress.get(note_id)
        if current is None:
            raise ValueError("저장된 lane을 찾을 수 없습니다")
        resumed = replace(current, lane_status=LaneStatus.ACTIVE, lane_failure=None)
        self.progress[note_id] = resumed
        return resumed

    async def update_auth_blocked_lanes_active(self) -> tuple[Tsid, ...]:
        resumed = tuple(
            note_id
            for note_id, progress in self.progress.items()
            if progress.lane_status is LaneStatus.BLOCKED_AUTH
        )
        for note_id in resumed:
            await self.update_lane_active(note_id)
        return resumed

    async def count_deliveries_by_note_id(self, note_id: Tsid, from_sequence: int) -> int:
        return sum(
            1
            for item in self.log
            if item.note_id == note_id
            and item.from_sequence == from_sequence
            and counts_as_delivery(item.failure)
        )

    async def find_processed_ranges_by_note_id(self, note_id: Tsid) -> tuple[tuple[int, int], ...]:
        return tuple(
            sorted(
                (item.from_sequence, item.to_sequence)
                for item in self.log
                if item.note_id == note_id and item.status is AttemptStatus.PROCESSED
            )
        )

    async def find_waiting_attempts(self, note_id: Tsid, now: datetime) -> tuple[AttemptDto, ...]:
        return tuple(
            item for item in self.log if item.note_id == note_id and self._is_due(item, now)
        )

    async def update_relayed_attempts(
        self, at: datetime, resolved: Sequence[Tsid], relayed: Mapping[Tsid, datetime]
    ) -> None:
        self.relays += 1
        for run_key in resolved:
            self._replace_waiting(run_key, None)
        for run_key, retry_at in relayed.items():
            self.relayed[run_key] = at
            self._replace_waiting(run_key, retry_at)

    async def update_waiting_attempts_due(
        self, note_id: Tsid, at: datetime, span: tuple[int, int] | None = None
    ) -> tuple[AttemptDto, ...]:
        pulled = [
            item
            for item in self.log
            if item.note_id == note_id
            and is_waiting(item.status, item.next_attempt_at)
            and (span is None or (item.from_sequence <= span[1] and item.to_sequence >= span[0]))
        ]
        for item in pulled:
            self._replace_waiting(item.run_key, at)
        return tuple(
            replace(item, next_attempt_at=at)
            for item in sorted(pulled, key=lambda a: a.from_sequence)
        )

    def _replace_waiting(self, run_key: Tsid, next_attempt_at: datetime | None) -> None:
        for index, item in enumerate(self.log):
            if item.run_key == run_key and item.status is AttemptStatus.FAILED:
                self.log[index] = replace(item, next_attempt_at=next_attempt_at)

    @staticmethod
    def _is_due(item: AttemptDto, now: datetime) -> bool:
        return (
            is_waiting(item.status, item.next_attempt_at)
            and item.next_attempt_at is not None
            and item.next_attempt_at <= now
        )

    async def save_started_attempt(self, attempt: AttemptDto) -> bool:
        if attempt.status is not AttemptStatus.STARTED:
            raise ValueError("STARTED 시도만 세울 수 있습니다")
        if self.find(attempt.run_key) is not None:
            raise ValueError("run key 는 중복될 수 없습니다")
        self.progress.setdefault(attempt.note_id, LiveProgressDto(attempt.note_id, 0, None))
        if self.open_attempt(attempt.note_id) is not None:
            return False
        self.log.append(replace(attempt, started_at=self.now))
        return True

    async def update_attempt_processed(self, attempt: AttemptDto) -> None:
        if attempt.status is not AttemptStatus.PROCESSED:
            raise ValueError("PROCESSED 시도만 기록할 수 있습니다")
        self._close(attempt)
        self._advance(attempt)
        self.processed_at[attempt.note_id] = self.now

    async def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNoteDto, ...]:
        due = [
            UnindexedNoteDto(note_id, progress.boundary_sequence, self.processed_at[note_id])
            for note_id, progress in self.progress.items()
            if progress.lane_status is LaneStatus.ACTIVE
            and note_id in self.processed_at
            and progress.boundary_sequence is not None
            and progress.watermark_sequence == progress.boundary_sequence
            and (
                note_id not in self.indexed_at
                or self.indexed_at[note_id] < self.processed_at[note_id]
            )
        ]
        return tuple(sorted(due, key=lambda note: note.processed_at)[:limit])

    async def update_indexed_at(self, note_id: Tsid, processed_at: datetime) -> None:
        if note_id not in self.indexed_at or self.indexed_at[note_id] < processed_at:
            self.indexed_at[note_id] = processed_at

    async def update_attempt_failed(self, attempt: AttemptDto, *, advance_watermark: bool) -> None:
        if attempt.status is not AttemptStatus.FAILED:
            raise ValueError("FAILED 시도만 기록할 수 있습니다")
        self._close(attempt)
        if attempt.next_attempt_at is not None:
            for index, item in enumerate(self.log):
                if (
                    item.note_id == attempt.note_id
                    and item.run_key != attempt.run_key
                    and item.status is AttemptStatus.FAILED
                    and item.next_attempt_at is not None
                    and item.from_sequence >= attempt.from_sequence
                    and item.to_sequence <= attempt.to_sequence
                ):
                    self.log[index] = replace(item, next_attempt_at=None)
        if advance_watermark:
            self._advance(attempt)

    async def find_judged_by_note_id(self, note_id: Tsid) -> frozenset[str]:
        return frozenset(self.relation_judged.get(note_id, ()))

    async def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNoteDto, ...]:
        found = []
        for note_id, progress in self.progress.items():
            mark = self.relation_marks.get(note_id, 1)
            if (
                progress.lane_status is LaneStatus.ACTIVE
                and progress.watermark_sequence
                and mark > self.relation_drained.get(note_id, 0)
            ):
                found.append(
                    UnjudgedNoteDto(
                        note_id,
                        progress.watermark_sequence,
                        frozenset(self._unjudged(note_id)),
                        mark,
                        progress.boundary_sequence is not None,
                    )
                )
        return tuple(found[:limit])

    async def defer_mark(self, note_id: Tsid) -> None:
        self.deferred.append(note_id)

    async def mark_drained(self, note_id: Tsid, mark: int) -> None:
        if self.relation_marks.get(note_id, 1) == mark and not self._unjudged(note_id):
            self.relation_drained[note_id] = mark

    def _unjudged(self, note_id: Tsid) -> set[str]:
        return self.indexed_open.get(note_id, set()) - self.relation_judged.get(note_id, set())

    async def save_judged(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        self.relation_judged.setdefault(note_id, set()).update(propositions)

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return self.relation_leases.setdefault(note_id, owner) == owner

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        if self.relation_leases.get(note_id) == owner:
            del self.relation_leases[note_id]

    def _next_waiting_at(self, note_id: Tsid) -> datetime | None:
        due = [
            item.next_attempt_at
            for item in self.log
            if item.note_id == note_id
            and is_waiting(item.status, item.next_attempt_at)
            and item.next_attempt_at is not None
        ]
        return min(due, default=None)

    def _has_waiting(self, note_id: Tsid) -> bool:
        return any(item.note_id == note_id and self._is_due(item, self.now) for item in self.log)

    def find(self, run_key: Tsid) -> AttemptDto | None:
        return next((item for item in self.log if item.run_key == run_key), None)

    def open_attempt(self, note_id: Tsid) -> AttemptDto | None:
        return next(
            (item for item in self.log if item.note_id == note_id and item.status.is_open), None
        )

    def _close(self, attempt: AttemptDto) -> None:
        index = next(
            (i for i, item in enumerate(self.log) if item.run_key == attempt.run_key), None
        )
        if index is None or self.log[index].note_id != attempt.note_id:
            raise ValueError("저장된 attempt를 찾을 수 없습니다")
        if not self.log[index].status.is_open:
            raise ValueError("닫힌 attempt의 결과는 바꿀 수 없습니다")
        self.log[index] = attempt

    def _advance(self, attempt: AttemptDto) -> None:
        current = self.progress[attempt.note_id]
        self.progress[attempt.note_id] = replace(
            current,
            watermark_sequence=next_watermark(
                current.watermark_sequence, current.boundary_sequence, attempt.to_sequence
            ),
        )
