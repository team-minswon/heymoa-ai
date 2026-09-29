from abc import ABC, abstractmethod
from collections.abc import Sequence

from heymoa.application.dto.live.events import LiveEvent
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveEvents"]


class LiveEvents(ABC):
    """노트마다 하나인 실시간 사건 스트림입니다. ack 하지 않은 사건 묶음이 곧 진행 중인 배치입니다."""

    @abstractmethod
    async def read_batch(self, note_id: Tsid) -> tuple[LiveEvent, ...]:
        """이 노트의 사건을 위치 순으로 돌려줍니다.

        ack 하지 않은 것(내 것과, 죽은 소비자가 오래 쥔 것)을 앞에, 새 것을 뒤에 둡니다.
        읽었다고 없어지지 않습니다 — `acknowledge` 전까지 다음 호출이 또 돌려줍니다.
        """

    @abstractmethod
    async def acknowledge(self, note_id: Tsid, event_ids: Sequence[str]) -> None: ...

    @abstractmethod
    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        """다시 넣은 전사가 남아 있을 수 있는 노트입니다. discovery 가 이것도 이번 tick 에 듭니다.

        발행하는 쪽이 올리고(우리 `publish_reprocess`, 서버의 발행도 같은 약속) 읽었을 때 사건이
        하나도 없으면 내립니다. 끝난 회의는 서버 목록에도 밀린 진행에도 없어서 이것 없이는
        그 노트의 재처리 요청이 영영 안 읽힙니다.
        """

    @abstractmethod
    async def publish_reprocess(self, note_id: Tsid, segments: Sequence[CommittedSegment]) -> None:
        """대기 칸의 구간을 원래 전사 줄 단위로 다시 넣습니다. 게이트가 다시 자릅니다."""
