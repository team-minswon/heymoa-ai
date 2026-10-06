from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import datetime

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["LiveProgressRepository"]


class LiveProgressRepository(ABC):
    """노트당 진행 상태 셋(워터마크·경계·lane)과 시도 로그입니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def find_by_note_id(self, note_id: Tsid) -> LiveProgressDto | None: ...

    @abstractmethod
    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        """진행 상태와 열린 시도를 **한 번에** 돌려줍니다.

        따로 부르면 활성 회의 수만큼 왕복이 두 배가 됩니다.
        """

    @abstractmethod
    async def find_states_by_note_ids(
        self, note_ids: Sequence[Tsid]
    ) -> dict[Tsid, LiveNoteStateDto]:
        """여러 note 의 `load_state` 를 한 번에 읽습니다. 진행이 없는 note 는 빠집니다.

        잠그기 전에 할 일 없는 회의를 거르는 용도입니다. 잠근 뒤에는 `load_state` 로 다시 봅니다.
        """

    @abstractmethod
    async def find_pending_note_ids(self) -> tuple[Tsid, ...]: ...

    @abstractmethod
    async def update_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto: ...

    @abstractmethod
    async def update_lane_blocked(
        self, note_id: Tsid, *, status: LaneStatus, failure: str
    ) -> LiveProgressDto: ...

    @abstractmethod
    async def update_lane_active(self, note_id: Tsid) -> LiveProgressDto: ...

    @abstractmethod
    async def update_lane_idle(self, note_id: Tsid, watermark_sequence: int, failure: str) -> bool:
        """서 있는 lane 을 `STOPPED_IDLE` 로 내립니다. 워터마크가 읽은 그대로이고 경계가 없을 때만입니다.

        Returns:
            내렸나입니다. 그사이 다른 인스턴스가 진행했으면 거짓입니다.
        """

    @abstractmethod
    async def update_auth_blocked_lanes_active(self) -> tuple[Tsid, ...]:
        """자격 증명 때문에 멈춘 lane 을 전부 되살리고 되살린 회의를 돌려줍니다.

        **기동 때 한 번만 부릅니다.** 자격 증명이 바뀌는 신호가 프로세스 재기동이고,
        폴링에서 부르면 잘못된 키로 무한 재시도가 되어 이것이 막으려던 일이 그대로
        일어납니다. 키가 아직 틀렸으면 회의마다 한 번 더 부딪히고 다시 멈춥니다.
        """

    @abstractmethod
    async def count_deliveries_by_note_id(self, note_id: Tsid, from_sequence: int) -> int:
        """이 자리에서 시작하는 구간을 지금까지 몇 번 들었나입니다. 다음 시도의 배달 횟수는 이 값 더하기 1 입니다."""

    @abstractmethod
    async def save_started_attempt(self, attempt: AttemptDto) -> bool:
        """시도를 로그에 엽니다. 진행 행이 없으면 같이 만듭니다.

        Returns:
            열었으면 참. 그 회의에 이미 열린 시도가 있으면(다른 태스크가 처리 중) 아무것도 안 넣고
            거짓입니다 — 회의당 열린 시도 하나가 겹침 막이입니다.
        """

    @abstractmethod
    async def update_attempt_processed(self, attempt: AttemptDto) -> None:
        """시도를 닫고 워터마크를 구간 끝으로 전진시킵니다."""

    @abstractmethod
    async def find_processed_ranges_by_note_id(self, note_id: Tsid) -> tuple[tuple[int, int], ...]:
        """`PROCESSED` 로 닫힌 시도의 구간입니다. 다시 든 줄이 이미 처리됐는지 이것으로 봅니다."""

    @abstractmethod
    async def find_waiting_attempts(self, note_id: Tsid, now: datetime) -> tuple[AttemptDto, ...]:
        """대기 칸에서 다시 들 때가 된 구간입니다."""

    @abstractmethod
    async def update_relayed_attempts(
        self, at: datetime, resolved: Sequence[Tsid], relayed: Mapping[Tsid, datetime]
    ) -> None:
        """대기 칸을 한 번 돈 결과를 한 트랜잭션으로 남깁니다.

        Args:
            at: 다시 든 시각입니다.
            resolved: 뒤의 처리로 다 덮인 구간입니다. 다시 들 시각을 지웁니다.
            relayed: 이번 tick 에 다시 든 구간과 다음 확인 시각입니다. **닫지 않습니다** —
                다시 든 처리가 또 실패하거나 중간에 죽어도 그 시각에 다시 봅니다.
        """

    @abstractmethod
    async def update_waiting_attempts_due(
        self, note_id: Tsid, at: datetime, span: tuple[int, int] | None = None
    ) -> tuple[AttemptDto, ...]:
        """대기 칸의 다음 확인 시각을 `at` 으로 당기고, 당긴 시도를 구간 순으로 돌려줍니다.

        Args:
            span: 주면 이 구간과 겹치는 대기 칸만 당깁니다.

        뒤의 처리로 이미 닫힌 구간(다시 들 시각이 빈 것)은 당기지 않습니다. 되살리면 처리된 줄을
        한 번 더 읽습니다.
        """

    @abstractmethod
    async def update_attempt_failed(self, attempt: AttemptDto, *, advance_watermark: bool) -> None:
        """시도를 실패로 닫습니다.

        Args:
            attempt: `FAILED` 로 바꾼 시도. 대기 칸으로 옮기는 것이면 `next_attempt_at` 이 있습니다.
            advance_watermark: 배달 상한을 넘어 대기 칸으로 옮기는 것이면 참입니다. 워터마크를
                구간 끝으로 옮겨 그 노트의 다음 배치를 막지 않습니다.
        """
