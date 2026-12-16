"""인용 실패가 난 답을 한 번 고쳐 쓰게 합니다."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.application.policies.chat import RepairSpec
from heymoa.application.services.chat.citation_check import CitationCheck, check_citations
from heymoa.infrastructure.agent.chatbot.citation_marks import claims_of, strip_marks
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.observability import REPAIR
from heymoa.infrastructure.rendering.data_tags import notice
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["REPAIR_PROMPT", "Ask", "repair_answer"]

REPAIR_PROMPT = "chat/repair"
"""고쳐 쓰라는 지시의 프롬프트 이름입니다."""

UNKNOWN_LABELS = "번호표에 없는 번호: "
UNCITED_LINES = "표식 없는 줄: "

type Ask = Callable[[Sequence[AnyMessage]], Awaitable[object]]
"""처음 답과 같은 지시·근거·이력 뒤에 메시지를 더 붙여 모델을 한 번 부릅니다."""


async def repair_answer(
    answer: AIMessage,
    spec: RepairSpec,
    ask: Ask,
    prompts: PromptSource,
    context: AgentContext,
) -> AIMessage:
    """고쳐 쓸 실패가 있으면 한 번 고쳐 씁니다.

    Returns:
        고쳐 쓴 답입니다. 고칠 실패가 없거나, 고쳐 쓰는 호출이 시간을 넘기거나 실패했거나, 도구를
        부르거나 빈 답을 냈으면 받은 답입니다.
    """
    if not spec.enabled or answer.tool_calls:
        return answer
    text = to_visible_text(answer.content)
    check = check_citations(claims_of(text), context.references)
    if len(text) > spec.max_answer_chars or not check.is_failing(spec.max_uncited_ratio):
        return answer
    metrics = context.metrics
    metrics.count_repair()
    with metrics.stage(REPAIR):
        repaired = await _ask_once(answer, check, spec, ask, prompts)
    if repaired is None:
        return answer
    metrics.record_repair_usage(repaired.usage_metadata, repaired.id)
    repaired_text = to_visible_text(repaired.content)
    if repaired.tool_calls or not strip_marks(repaired_text).strip():
        return answer
    recheck = check_citations(claims_of(repaired_text), context.references)
    if not recheck.is_failing(spec.max_uncited_ratio):
        metrics.count_repair_passed()
    return repaired


async def _ask_once(
    answer: AIMessage, check: CitationCheck, spec: RepairSpec, ask: Ask, prompts: PromptSource
) -> AIMessage | None:
    """상한 시간 안에 고쳐 쓴 답을 받습니다.

    Returns:
        시간을 넘겼거나 실패했으면 None 입니다.
    """

    async def rewrite() -> object:
        instruction = (await prompts.resolve(REPAIR_PROMPT)).text
        feedback = HumanMessage(notice(_feedback(instruction, check, spec)))
        return await ask([answer, feedback])

    try:
        reply = await asyncio.wait_for(rewrite(), spec.timeout_seconds)
    except Exception:  # noqa: BLE001
        return None
    return reply if isinstance(reply, AIMessage) else None


def _feedback(instruction: str, check: CitationCheck, spec: RepairSpec) -> str:
    """지시 뒤에 이 답에서 걸린 것을 붙입니다. 표식 없는 줄은 문턱을 줬을 때만 알립니다."""
    lines = [instruction.rstrip()]
    if check.unknown_labels:
        lines.append(UNKNOWN_LABELS + ", ".join(dict.fromkeys(check.unknown_labels)))
    if spec.max_uncited_ratio is not None and check.uncited:
        lines.append(f"{UNCITED_LINES}{check.uncited}/{check.claims}")
    return "\n".join(lines)
