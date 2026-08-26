from abc import ABC, abstractmethod

from heymoa.application.dto.live_dispatch import LiveNoteState, LiveProgress, PreparedAttempt
from heymoa.application.dto.live_transitions import DurableTransition
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = ["LiveProgressRepository"]


class LiveProgressRepository(ABC):
    @abstractmethod
    async def get(self, note_id: Tsid) -> LiveProgress | None: ...

    @abstractmethod
    async def state(self, note_id: Tsid) -> LiveNoteState:
        """진행 상태와 미해결 attempt 를 **한 번에** 돌려줍니다.

        `get` 과 `unresolved` 를 따로 부르면 활성 회의 수만큼 왕복이 두 배가 됩니다.
        """

    @abstractmethod
    async def pending_note_ids(self) -> tuple[Tsid, ...]: ...

    @abstractmethod
    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress: ...

    @abstractmethod
    async def block_lane(
        self, note_id: Tsid, *, status: LaneStatus, failure: str
    ) -> LiveProgress: ...

    @abstractmethod
    async def resume_lane(self, note_id: Tsid) -> LiveProgress: ...

    @abstractmethod
    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None: ...

    @abstractmethod
    async def save_prepared(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def promote_prepared(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None: ...

    @abstractmethod
    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        """Caller가 note별 SingleFlight를 보유한 상태에서만 호출해야 합니다."""
