"""무엇을 근거로 삼나. **리트리버 하나 = 모듈 하나입니다.**

profile이 `context:` 한 줄로 고릅니다. 새 근거 방식은 모듈 하나와 아래 표의 한 줄이고,
오케스트레이터도 runner도 안 엽니다.

지금은 둘입니다. `scoped` 가 붙인 것은 통째로 나머지는 목록으로 싣고, `corrective` 는 그 위에서
근거가 질문에 모자라면 검색을 미리 돌립니다. 예전에는 `whole_note`(노트 통째)와 `note_index`
(목록만)가 갈려 있었는데 범위가 대화가 아니라 턴에 붙게 되면서 **한 턴 안에서 둘 다 필요해져**
`scoped` 하나로 합쳤습니다.
"""

from collections.abc import Callable, Mapping

from heymoa.application.policies.chat import ContextKind, TurnLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers import corrective, scoped
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["RETRIEVERS", "Retriever", "build_retriever"]

RETRIEVERS: Mapping[ContextKind, Callable[[TurnLimits, ToolDeps], Retriever]] = {
    ContextKind.SCOPED: lambda limits, deps: scoped.Scoped(limits.rendering, deps.knowledge),
    ContextKind.CORRECTIVE: corrective.Corrective,
}
"""근거 방식 하나 = 이 표의 한 줄입니다. 받는 값은 턴 예산과 도구가 물고 있는 조회 창구입니다."""


def build_retriever(kind: ContextKind, limits: TurnLimits, deps: ToolDeps) -> Retriever:
    return RETRIEVERS[kind](limits, deps)
