from typing import Protocol

from heymoa.application.dto.action_context import ActionContext, ActionContextQuery


class ActionContextReader(Protocol):
    async def read(self, query: ActionContextQuery) -> ActionContext:
        """권한과 대상 revision을 확인하고 같은 읽기의 근거와 이력을 반환합니다.

        직접 근거를 먼저 읽고 주변 발언과 이력을 한도 안에서 제공합니다.
        생략한 문맥이나 이력이 있으면 truncated로 표시합니다.
        저장 이력을 제공할 수 없으면 빈 이력 대신 history=None을 반환합니다.
        응답 형식·불변식 위반은 KnowledgeReadError로 번역하고 취소는 전파합니다.
        """
        ...
