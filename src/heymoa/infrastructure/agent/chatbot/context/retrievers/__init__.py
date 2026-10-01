"""턴 앞에 싣는 근거입니다. 지도 하나(`TurnMap`)이고, 본문은 모델이 도구로 꺼냅니다."""

from heymoa.application.policies.chat import ProposalMapSpec, TurnLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["Retriever", "build_retriever"]

_MAP_OFF = ProposalMapSpec()


def build_retriever(
    limits: TurnLimits, deps: ToolDeps, proposal_map: ProposalMapSpec = _MAP_OFF
) -> Retriever:
    """받는 값은 턴 예산과 도구가 물고 있는 조회 창구, 명제 지도 스위치입니다."""
    return TurnMap(limits.rendering, deps.knowledge, proposal_map)
