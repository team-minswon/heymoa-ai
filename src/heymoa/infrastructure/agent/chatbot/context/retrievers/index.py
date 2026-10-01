"""`scoped` 가 읽는 것을 색인으로만 싣습니다. 본문은 모델이 도구로 그때 읽습니다.

범위 회의록은 번호·제목·날짜·상태와 요약 첫머리, 승인 항목·할 일은 앞부분만 자른 줄입니다.
워크스페이스 노트 목록과 선택 프로젝트 줄은 `scoped` 와 같습니다. 읽는 순서와 번호 매김도 같아서
두 방식을 실험으로 맞대도 같은 회의록·항목이 같은 번호(N·P·K)를 받습니다.

절마다 색인이라는 안내를 붙입니다. 프롬프트의 「일부만 실렸다는 표시가 있으면 더 읽는다」 규칙이
그 안내를 보고 도구를 부릅니다. 모드마다 프롬프트를 나누지 않아 캐시 접두사가 그대로입니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import NoteSnapshot
from heymoa.application.dto.project_knowledge import KnowledgeItems, KnowledgeReadFailure
from heymoa.infrastructure.agent.chatbot.context.retrievers.scoped import Scoped

__all__ = ["Index"]


class Index(Scoped):
    def _loads_whole_scope(self, snapshots: Sequence[NoteSnapshot]) -> bool:
        return False

    def _loads_whole_knowledge(
        self,
        items: Sequence[KnowledgeItems | KnowledgeReadFailure],
        tasks: Sequence[KnowledgeItems | KnowledgeReadFailure],
    ) -> bool:
        return False
