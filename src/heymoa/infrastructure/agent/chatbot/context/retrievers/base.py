"""리트리버가 지키는 계약.

`Protocol`이 아니라 `ABC`입니다. 구현체가 상속을 명시해서 파일 하나만 열어도 어느
계약을 지키는 코드인지 보입니다 (`spec.md` B절).

근거는 섹션으로 냅니다. 프롬프트가 `{{scope}}` 같은 슬롯으로 자리를 정하고, 슬롯이 없는
프롬프트에서는 지시 다음 이력 앞에 순서대로 붙습니다(`llm/template.py`).
"""

from abc import ABC, abstractmethod

from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["KNOWLEDGE", "NOTES", "PROJECTS", "PROPOSALS", "SCOPE", "Retriever"]

SCOPE = "scope"
"""범위에 붙은 회의록의 요약과 짧은 전사."""

PROPOSALS = "proposals"
"""범위 회의의 명제 지도. 정책 스위치가 켜졌을 때만 찹니다."""

PROJECTS = "projects"
"""선택 프로젝트 번호."""

NOTES = "notes"
"""워크스페이스 노트 목록."""

KNOWLEDGE = "knowledge"
"""선택 프로젝트의 승인 항목 색인."""


class Retriever(ABC):
    @abstractmethod
    async def build_sections(self, context: AgentContext) -> Sections:
        """프롬프트에 끼울 근거입니다. 이름은 위 상수이고 순서가 슬롯 없는 프롬프트의 순서입니다."""
