"""턴 앞에 싣는 근거입니다. 지도 하나(`TurnMap`)를 싣고 본문은 모델이 도구로 꺼냅니다."""

from heymoa.application.policies.chat import TurnLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["Retriever", "build_retriever"]


def build_retriever(limits: TurnLimits, deps: ToolDeps) -> Retriever:
    """턴의 근거를 고르는 리트리버를 만듭니다.

    Args:
        limits: 턴 예산입니다.
        deps: 도구가 물고 있는 조회 창구입니다.
    """
    return TurnMap(limits.rendering, deps.knowledge, deps.phrases)
