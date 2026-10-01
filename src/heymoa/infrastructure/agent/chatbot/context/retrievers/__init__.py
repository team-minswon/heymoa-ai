"""무엇을 근거로 삼나. 리트리버 하나 = 모듈 하나입니다.

profile이 `context:` 한 줄로 고릅니다. 새 근거 방식은 모듈 하나와 아래 표의 한 줄이고,
오케스트레이터도 runner도 안 엽니다.

`scoped` 는 붙인 것은 통째로, 나머지는 목록으로 싣습니다. `index` 는 같은 것을 색인으로만 싣고
본문은 모델이 도구로 읽습니다. `auto` 는 턴마다 범위 크기를 보고 두 렌더 중 하나를 고릅니다.
"""

from collections.abc import Callable, Mapping

from heymoa.application.policies.chat import ContextKind, ProposalMapSpec, TurnLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers import auto, index, scoped
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["RETRIEVERS", "Retriever", "build_retriever"]

RETRIEVERS: Mapping[ContextKind, Callable[[TurnLimits, ToolDeps, ProposalMapSpec], Retriever]] = {
    ContextKind.SCOPED: lambda limits, deps, map_: scoped.Scoped(
        limits.rendering, deps.knowledge, map_
    ),
    ContextKind.INDEX: lambda limits, deps, map_: index.Index(
        limits.rendering, deps.knowledge, map_
    ),
    ContextKind.AUTO: lambda limits, deps, map_: auto.Auto(limits.rendering, deps.knowledge, map_),
}
"""근거 방식 하나 = 이 표의 한 줄입니다. 받는 값은 턴 예산과 도구가 물고 있는 조회 창구,
명제 지도 스위치입니다. 지도는 근거 방식과 따로 켜고 끕니다."""


_MAP_OFF = ProposalMapSpec()


def build_retriever(
    kind: ContextKind,
    limits: TurnLimits,
    deps: ToolDeps,
    proposal_map: ProposalMapSpec = _MAP_OFF,
) -> Retriever:
    return RETRIEVERS[kind](limits, deps, proposal_map)
