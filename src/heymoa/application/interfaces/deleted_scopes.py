from typing import Protocol

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["DeletedScopeRepository"]


class DeletedScopeRepository(Protocol):
    """삭제된 프로젝트·채팅의 행을 지웁니다. 저장 실패는 `StorageError` 로 올립니다.

    두 메서드 모두 삭제 표식과 행 삭제를 한 트랜잭션에 합니다. 두 번 불러도 같고 두 번째는 0 을
    돌려줍니다.
    """

    async def delete_project(self, project_id: Tsid) -> int:
        """프로젝트 지식 색인을 지우고 그 프로젝트의 색인 쓰기를 영구히 막습니다. 지운 행 수를 돌려줍니다."""
        ...

    async def delete_chat(self, chat_id: Tsid) -> int:
        """채팅 체크포인트를 지우고 그 채팅의 새 턴과 늦은 체크포인트 쓰기를 막습니다. 지운 행 수를 돌려줍니다."""
        ...
