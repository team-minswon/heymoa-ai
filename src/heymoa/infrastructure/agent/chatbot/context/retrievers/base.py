"""리트리버가 지키는 계약입니다."""

from abc import ABC, abstractmethod

from heymoa.infrastructure.llm.prompts.template import Sections
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["KNOWLEDGE", "NOTES", "PROJECTS", "SCOPE", "Retriever"]

SCOPE = "scope"
"""범위에 붙은 회의록의 요약과 짧은 전사입니다."""


PROJECTS = "projects"
"""선택 프로젝트 번호입니다."""

NOTES = "notes"
"""워크스페이스 노트 목록입니다."""

KNOWLEDGE = "knowledge"
"""선택 프로젝트의 승인 항목 색인입니다."""


class Retriever(ABC):
    @abstractmethod
    async def build_sections(self, context: AgentContext) -> Sections:
        """프롬프트에 끼울 근거 섹션을 돌려줍니다. 순서가 슬롯 없는 프롬프트에 붙는 순서입니다."""
