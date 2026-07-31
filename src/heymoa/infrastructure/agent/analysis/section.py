"""섹션 하나를 만드는 노드.

**한 번의 모델 호출이 전부입니다.** 자기 칸 하나만 쓰고 남의 결과를 안 봅니다. 그래서
셋이 같이 돌 수 있습니다.

타임아웃을 `add_node(timeout=)`이 아니라 노드 안에 겁니다. 그쪽은 코루틴을 취소하고
예외를 **노드 밖에서** 올려서, 우리가 원인을 분류할 자리에 없습니다. 안에서 걸면
`retry_policy`가 보고 재시도하고, 끝까지 실패하면 분류된 채로 올라갑니다.
"""

import asyncio
import logging

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.runtime import Runtime

from heymoa.application.policies.sections import AnalysisLimits, SectionPolicy
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.state import SECTIONS, TRANSCRIPT, AnalysisState
from heymoa.infrastructure.agent.state import Node
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.observability import CONTEXT_FETCH, MODEL

__all__ = ["node_name", "build_section_node"]

logger = logging.getLogger(__name__)


def node_name(key: str) -> str:
    """trace에서 무엇을 하는 단계인지 읽히게 동사를 앞에 둡니다.

    상태 키(`overview`)를 그대로 쓰면 명사가 되어 그래프 그림이 안 읽힙니다.
    """
    return f"generate-{key.replace('_', '-')}"


def build_section_node(
    section: SectionPolicy,
    model: BaseChatModel,
    prompts: PromptSource,
    limits: AnalysisLimits,
) -> Node:
    async def generate(
        state: AnalysisState, runtime: Runtime[AnalysisContext]
    ) -> dict[str, dict[str, str]]:
        attempt = _count_attempt(runtime.context, section.key)
        metrics = runtime.context.metrics
        with metrics.stage(CONTEXT_FETCH):
            prompt = await prompts.resolve(section.prompt)
        with metrics.stage(MODEL):
            async with asyncio.timeout(limits.timeout_seconds):
                response = await call_linked(
                    model,
                    prompt,
                    [SystemMessage(prompt.text)],
                    [HumanMessage(state[TRANSCRIPT])],
                    # **섹션마다 다른 것은 맨 뒤입니다.** 앞에 두면 셋이 같은 전사를 쓰고도
                    # 캐시가 한 번도 안 걸립니다. 지시문이 "위 회의에서"로 시작하는 이유입니다.
                    [HumanMessage(section.instruction)],
                    _trace(section.key, attempt, runtime.context.run_key),
                )
        # **분석의 첫 산출물은 첫 섹션 완료입니다.** 셋이 같이 도니 가장 빠른 것이 여기를
        # 먼저 지나갑니다. 사용자가 뭔가 볼 수 있게 되는 시점이 그때입니다.
        metrics.mark_output()
        metrics.count_event()
        metrics.record_usage(getattr(response, "usage_metadata", None))
        return {SECTIONS: {section.key: _text(response)}}

    return generate


def _count_attempt(context: AnalysisContext, key: str) -> int:
    """몇 번째 시도인지 세고, 두 번째부터는 알립니다.

    안 세면 재시도가 늘어도 예산만 조용히 넘깁니다.
    """
    attempts = context.attempts
    attempts[key] = attempts.get(key, 0) + 1
    if attempts[key] > 1:
        logger.warning(
            "섹션을 다시 시도합니다: section=%s attempt=%s run_key=%s",
            key,
            attempts[key],
            context.run_key,
        )
    return attempts[key]


def _trace(key: str, attempt: int, run_key: str) -> RunnableConfig:
    """**어느 섹션이 몇 번째 시도인지 trace에 싣습니다.**

    재시도를 섹션별로 조절할 수 있게 만들어도, 어느 섹션이 흔들리는지 안 보이면 조절할
    근거가 없습니다. Langfuse에서 `section`으로 갈라 `attempt`를 보는 것이 그 근거입니다.
    """
    return {
        "run_name": f"generate-{key.replace('_', '-')}",
        "metadata": {"section": key, "attempt": attempt, "run_key": run_key},
        "tags": [f"section:{key}"],
    }


def _text(response: object) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, str):
        return content
    return "".join(part for part in content if isinstance(part, str))
