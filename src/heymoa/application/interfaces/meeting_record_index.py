"""회의록 항목 색인의 port 입니다. 승인 사건을 따라잡고 외부 에이전트 검색이 읽습니다."""

from collections.abc import Sequence
from typing import Protocol

from heymoa.application.dto.meeting_record import (
    MeetingRecordChangesDto,
    MeetingRecordChangesReadDto,
    MeetingRecordItemDto,
    MeetingRecordScoreDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingRecordChanges", "MeetingRecordIndexRepository"]


class MeetingRecordChanges(Protocol):
    async def read_changes(
        self, reader: KnowledgeReaderDto, query: MeetingRecordChangesReadDto
    ) -> MeetingRecordChangesDto:
        """`query.since` 승인 버전 뒤로 승인된 회의록 항목을 한 쪽 읽습니다.

        커서는 첫 쪽의 승인 버전을 고정합니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못하거나 응답이 계약과 다를 때입니다. 이어 읽는 사이
                승인 버전이 오르면 CONFLICT 입니다.
        """
        ...


class MeetingRecordIndexRepository(Protocol):
    """회의록 항목 색인을 저장하고 잽니다. 저장 실패는 `StorageError` 로 올립니다."""

    async def find_version(self, project_id: Tsid) -> int | None:
        """색인이 따라잡은 승인 버전을 돌려줍니다. 한 번도 따라잡지 않았으면 None 입니다."""
        ...

    async def apply_changes(
        self, project_id: Tsid, approval_version: int, items: tuple[MeetingRecordItemDto, ...]
    ) -> bool:
        """그 승인 버전의 변경분 한 쪽을 쓰고 빈 임베딩을 채웁니다.

        한 항목은 저장된 것과 revision 이 같거나 큰 쪽만 씁니다. 같은 노트 명제와 문장·모델이 같으면 그
        벡터를 쓰고, 나머지만 새로 임베딩합니다.

        Returns:
            다른 따라잡기가 더 새 승인 버전의 쪽을 이미 쓰기 시작했으면 아무것도 쓰지 않고 False 입니다.

        Raises:
            ValueError: 임베딩 제공자가 본문 수와 다른 수의 벡터를 돌려줬을 때입니다. 임베딩 호출 실패도
                그대로 올립니다.
        """
        ...

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        """색인이 그 승인 버전까지 따라잡았다고 적습니다. 적힌 것보다 클 때만 바꿉니다."""
        ...

    async def find_scores(
        self, note_ids: Sequence[str], query: str
    ) -> tuple[MeetingRecordScoreDto, ...]:
        """그 노트들의 항목 전체를 질의 하나로 표면형·의미 축에서 잽니다. 결과는 항목 id 순입니다.

        Raises:
            SearchUnavailableError: 질의를 임베딩하지 못했거나 색인을 읽지 못했을 때입니다.
        """
        ...
