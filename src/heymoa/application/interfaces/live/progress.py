from abc import ABC, abstractmethod

from heymoa.application.dto.live_dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus

__all__ = ["LiveProgressRepository"]


class LiveProgressRepository(ABC):
    @abstractmethod
    async def get(self, note_id: Tsid) -> LiveProgress | None: ...

    @abstractmethod
    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress: ...

    @abstractmethod
    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None: ...

    @abstractmethod
    async def save_prepared(self, attempt: PreparedAttempt) -> None: ...

    @abstractmethod
    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None: ...
