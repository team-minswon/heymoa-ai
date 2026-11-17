"""인용 실패가 난 답을 한 번 고쳐 쓰게 합니다.

코드로 확정되는 실패(`CitationCheck.is_failing`)만 봅니다. 근거가 그 줄을 뒷받침하는지는 판정이
필요해 여기서 보지 않습니다. 고친 답도 실패면 다시 고치지 않고 그대로 냅니다.

이 노드의 글은 스트림이 노드가 끝날 때까지 모아 둡니다(`stream/events.py` 의 `holds`).
그래서 고치기 전 답은 화면에도, 저장될 답에도 나가지 않습니다.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.application.policies.chat import RepairSpec
from heymoa.application.services.chat.citation_check import CitationCheck, check_citations
from heymoa.infrastructure.agent.chatbot.citation_marks import claims_of, strip_marks
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.observability import REPAIR
from heymoa.infrastructure.rendering.data_tags import notice
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["REPAIR_PROMPT", "Ask", "repair_answer"]

REPAIR_PROMPT = "chat/repair"
"""고쳐 쓰라는 지시입니다. 무엇이 틀렸는지는 코드가 뒤에 붙입니다."""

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
    """고쳐 쓸 실패면 한 번 고쳐 쓴 답을, 아니면 받은 답을 돌려줍니다.

    고쳐 쓰는 호출이 시간을 넘거나 실패했거나, 도구를 부르거나 빈 답을 내면 처음 답을 냅니다.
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
    """상한 시간 안에 고쳐 쓴 답입니다. 넘었거나 실패했으면 없습니다 — 처음 답은 멀쩡합니다."""

    async def rewrite() -> object:
        instruction = (await prompts.resolve(REPAIR_PROMPT)).text
        feedback = HumanMessage(notice(_feedback(instruction, check, spec)))
        return await ask([answer, feedback])

    try:
        reply = await asyncio.wait_for(rewrite(), spec.timeout_seconds)
    except Exception:  # noqa: BLE001 — 고쳐 쓰기가 실패해도 처음 답을 냅니다. 계측이 셉니다.
        return None
    return reply if isinstance(reply, AIMessage) else None


def _feedback(instruction: str, check: CitationCheck, spec: RepairSpec) -> str:
    """지시 뒤에 이 답에서 걸린 것을 붙입니다. 무엇이 틀렸는지 모르면 같은 번호를 또 답니다.

    표식 없는 줄은 문턱을 줬을 때만 알립니다. 안 주면 인사 줄에까지 번호를 달게 됩니다.
    """
    lines = [instruction.rstrip()]
    if check.unknown_labels:
        lines.append(UNKNOWN_LABELS + ", ".join(dict.fromkeys(check.unknown_labels)))
    if spec.max_uncited_ratio is not None and check.uncited:
        lines.append(f"{UNCITED_LINES}{check.uncited}/{check.claims}")
    return "\n".join(lines)
