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
    async def resume_auth_blocked(self) -> tuple[Tsid, ...]:
        """자격 증명 때문에 멈춘 lane 을 전부 되살리고 되살린 회의를 돌려줍니다.

        **기동 때 한 번만 부릅니다.** 자격 증명이 바뀌는 신호가 프로세스 재기동이고,
        폴링에서 부르면 잘못된 키로 무한 재시도가 되어 이것이 막으려던 일이 그대로
        일어납니다. 키가 아직 틀렸으면 회의마다 한 번 더 부딪히고 다시 멈춥니다.
        """

    @abstractmethod
    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None: ...

    @abstractmethod
    async def save_prepared(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def promote_prepared(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def count_republish(self, attempt: PreparedAttempt) -> int:
        """durable payload 를 다시 PUT 한 횟수를 올리고 그 값을 돌려줍니다.

        **`save_retryable_failure` 로 셀 수 없습니다.** 그 상태(`RETRYABLE_FAILURE`)는
        payload 가 없어야 한다는 불변식을 갖는데, 여기서 세는 것은 payload 를 이미 만든
        뒤의 재전송입니다 — 그 payload 를 버리면 안 됩니다.

        **메모리로도 셀 수 없습니다.** 프로세스가 바뀌거나 다른 컨테이너가 lock 을 잡으면
        상한이 처음부터 다시 시작해서 아무것도 안 막습니다.
        """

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
