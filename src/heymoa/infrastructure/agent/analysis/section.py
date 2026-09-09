"""섹션 하나를 만드는 노드.

**한 번의 모델 호출이 전부입니다.** 자기 칸 하나만 쓰고 남의 결과를 안 봅니다. 그래서
셋이 같이 돌 수 있습니다.

타임아웃을 `add_node(timeout=)`이 아니라 노드 안에 겁니다. 그쪽은 코루틴을 취소하고
예외를 **노드 밖에서** 올려서, 우리가 원인을 분류할 자리에 없습니다. 안에서 걸면
`retry_policy`가 보고 재시도하고, 끝까지 실패하면 분류된 채로 올라갑니다.
"""

import asyncio
import logging
import re
from typing import Any

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.runtime import Runtime
from pydantic import BaseModel, ConfigDict, Field, create_model

from heymoa.application.policies.sections import AnalysisLimits, SectionPolicy
from heymoa.application.services.context_sufficiency import is_supported
from heymoa.domain.entities.analysis import MeetingItem, SourceCandidate
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.state import (
    LEDGER,
    SECTIONS,
    TRANSCRIPT,
    AnalysisState,
    Items,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.template import Sections, assemble
from heymoa.infrastructure.observability import CONTEXT_FETCH, MODEL

TRANSCRIPT_SLOT = "transcript"
"""분석 프롬프트가 전사를 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

LEDGER_SLOT = "ledger"

__all__ = [
    "LEDGER_SLOT",
    "SectionItems",
    "TRANSCRIPT_SLOT",
    "build_section_node",
    "node_name",
    "section_schema",
    "bind_section_output",
]

logger = logging.getLogger(__name__)


STRICT = ConfigDict(extra="forbid")
"""**구조화 출력 스키마의 모든 object에 필요합니다.**

provider의 strict 모드는 `additionalProperties: false`를 요구하고, pydantic은 이 설정이
있을 때만 그것을 냅니다. 없으면 모델을 부르는 순간 400입니다 — 가짜 모델을 쓰는 테스트는
스키마를 안 보내므로 못 잡고, 프로덕션의 첫 분석에서 드러납니다.
"""

EVIDENCE_HINT = "이 항목이 나온 전사 줄 번호. 1~3개, 없으면 빈 배열"

SOURCE_HINT = (
    "이 항목이 직접 채택한 회의 중 후보 번호(C1, C2 …의 숫자). 후보와 항목이 같은 명제를 "
    "말할 때만 쓰며, 같은 근거 줄이나 관련 주제만으로는 채택하지 않는다. 확실하지 않거나 "
    "전사에서 직접 찾은 것이면 빈 배열"
)


class Item(BaseModel):
    """항목 하나와 그 항목을 쓰게 만든 전사 줄."""

    model_config = STRICT

    content: str = Field(description="항목 본문 한 줄. 목록 기호나 제목을 붙이지 않는다")
    evidence: list[int] = Field(description=EVIDENCE_HINT)
    source_candidates: list[int] = Field(description=SOURCE_HINT)


class SectionItems(BaseModel):
    """지시가 요구한 항목 목록."""

    model_config = STRICT

    items: list[Item]


def section_schema(limits: AnalysisLimits) -> type[SectionItems]:
    """그 섹션이 정한 개수 상한을 실은 구조화 출력 스키마입니다.

    **상한은 모델에 보내는 스키마에만 겁니다.** 검증으로 걸면 개수를 조금 넘긴 답 하나에
    섹션이 통째로 재시도되고, 넘어온 것을 자르는 폴백이 도달 불가가 됩니다.
    """
    item = create_model(
        "Item",
        __base__=Item,
        evidence=(
            list[int],
            Field(description=EVIDENCE_HINT, **_max_items_schema(limits.max_evidence)),
        ),
    )
    return create_model(
        "SectionItems",
        __base__=SectionItems,
        items=(list[item], Field(**_max_items_schema(limits.max_items))),
    )


def _max_items_schema(limit: int) -> dict[str, Any]:
    """개수를 발행 스키마에만 싣습니다. 검증은 붙지 않습니다."""
    return {"json_schema_extra": {"maxItems": limit}}


def bind_section_output(model: BaseChatModel, schema: type[SectionItems]) -> Runnable[Any, Any]:
    """섹션 하나가 받을 출력 모양을 못박습니다. live 분류와 같은 방식입니다.

    **방식을 안 적으면 스키마가 함수 호출 봉투를 쓰고 나갑니다.** 그러면 도구를 신고하는
    엔드포인트로만 갈 수 있고, 출력이 하나뿐인 자리에 모델이 고를 여지가 생깁니다.
    Responses API 에서는 `text.format` 이 그것을 말하는 자리입니다.

    **엄격 모드는 스키마를 권고가 아니라 제약으로 만듭니다.** 안 켜면 필드가 빠진 응답이
    파싱만 통과해 빈 섹션으로 조용히 성공합니다.

    `include_raw` 는 켠 채로 둡니다. 끄면 응답이 `AIMessage` 가 아니라 토큰 사용량이
    통째로 사라지고, 캐시 적중률이 0 으로 굳습니다.
    """
    return model.with_structured_output(schema, method="json_schema", strict=True, include_raw=True)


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
    schema = section_schema(limits)

    async def generate(state: AnalysisState, runtime: Runtime[AnalysisContext]) -> dict[str, Items]:
        attempt = _count_attempt(runtime.context, section.key)
        metrics = runtime.context.metrics
        with metrics.stage(CONTEXT_FETCH):
            prompt = await prompts.resolve(section.prompt)
        with metrics.stage(MODEL):
            async with asyncio.timeout(limits.timeout_seconds):
                # 모든 섹션이 같은 원장 snapshot을 보고, 모델이 항목별 채택 출처를
                # 같은 응답 안에서 직접 고릅니다.
                fixed, shared = assemble(prompt.text, _sources(state), trailing=HumanMessage)
                response = await call_linked(
                    bind_section_output(model, schema),
                    prompt,
                    fixed,
                    shared,
                    # **섹션마다 다른 것은 맨 뒤입니다.** 앞에 두면 셋이 같은 전사를 쓰고도
                    # 캐시가 한 번도 안 걸립니다. 지시문이 "위 회의에서"로 시작하는 이유입니다.
                    #
                    # 화자 상태별 한 줄도 여기 붙습니다. 전사 앞에 두면 같은 이유로 접두사가
                    # 갈려서, 기능은 멀쩡한데 비용만 세 배가 됩니다.
                    [HumanMessage(section.instruction_for(runtime.context.speaker_state))],
                    _trace(section.key, attempt, runtime.context.run_key),
                )
        # 응답 값이 어떻든 부른 값은 치렀습니다. 파싱 실패로 던지기 전에 먼저 셉니다.
        raw = _raw_message(response)
        metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
        parsed = _parsed_items(response)
        items = _resolve_references(parsed, section.key, runtime.context, limits)
        if len(parsed.items) >= limits.max_items:
            metrics.count_saturated_section()
        # **분석의 첫 산출물은 첫 섹션 완료입니다.** 셋이 같이 도니 가장 빠른 것이 여기를
        # 먼저 지나갑니다. 사용자가 뭔가 볼 수 있게 되는 시점이 그때입니다.
        metrics.mark_output()
        metrics.count_event()
        metrics.count_items(len(items), sum(len(item.evidence) for item in items))
        return {SECTIONS: {section.key: items}}

    return generate


def _sources(state: AnalysisState) -> Sections:
    """모델이 읽을 근거입니다. 전사가 정본이고 원장은 그 뒤에 옵니다.

    **원장이 없으면 그 자리가 통째로 빕니다.** 실시간 lane이 죽었거나 아직 안 켜진 회의도
    지금과 똑같이 분석됩니다.

    섹션마다 같은 것만 여기 둡니다. 섹션별로 다른 것을 여기 두면 셋이 같은 전사를 쓰고도
    캐시 접두사가 갈립니다.
    """
    return {TRANSCRIPT_SLOT: state[TRANSCRIPT], LEDGER_SLOT: state.get(LEDGER, "")}


def _raw_message(response: Any) -> Any:
    """토큰 사용량이 실려 오는 원본 메시지입니다."""
    return response.get("raw") if isinstance(response, dict) else None


def _parsed_items(response: Any) -> SectionItems:
    """**`include_raw=True`는 파싱 실패를 던지지 않고 담아서 줍니다.**

    여기서 올리지 않으면 스키마가 어긋난 응답이 빈 섹션으로 조용히 성공합니다.
    `OutputParserException`은 다시 부를 값이 있는 실패라 `timeouts.py`가 재시도로 봅니다.
    """
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, SectionItems):
        return parsed
    error = response.get("parsing_error") if isinstance(response, dict) else None
    if isinstance(error, Exception):
        raise error
    raise OutputParserException(f"구조화 출력을 읽지 못했습니다: {type(parsed).__name__}")


def _resolve_references(
    parsed: SectionItems, key: str, context: AnalysisContext, limits: AnalysisLimits
) -> tuple[MeetingItem, ...]:
    """모델이 답한 줄 번호를 세그먼트 id로 되돌립니다.

    **버리는 자리가 넷이고 사유가 다 다릅니다.** 하나로 묶어 세면 무엇을 고쳐야 하는지
    모릅니다 — 없는 번호는 프롬프트나 인덱스 표의 문제이고, 중복은 모델이 같은 줄을 두 번
    댄 것이고, 근거 초과와 항목 초과는 각각 다른 상한을 안 따른 것입니다.

    셋 다 조용히 버리면 안 됩니다. 그것이 이 레포가 원장에 올려둔 "실패 은폐"입니다.
    """
    table = context.segments
    items: list[MeetingItem] = []
    unknown = duplicated = overflowed = unsupported = unmatched = 0
    # 개수를 넘긴 답도 항목은 쓸 만합니다. 자르는 편이 섹션을 통째로 다시 부르는 것보다 쌉니다.
    kept = parsed.items[: limits.max_items]
    for item in kept:
        found = [found for index in item.evidence if (found := table.item_at(index)) is not None]
        unknown += len(item.evidence) - len(found)
        # 같은 줄을 두 번 대는 답이 나옵니다. 그대로 보내면 heymoa-server의 UNIQUE에
        # 부딪혀 저장이 통째로 500이 되고, 잡은 SUCCEEDED인데 항목이 반쪽만 남습니다.
        unique = tuple(dict.fromkeys(found))
        duplicated += len(found) - len(unique)
        # 자르는 것도 세는 것도 설정된 상한으로 합니다. 계약 상수를 보면 상한을 내려도
        # 안 듣습니다 — `MeetingItem`의 절단은 그 아래에 남는 계약 지킴이입니다.
        capped = unique[: limits.max_evidence]
        overflowed += len(unique) - len(capped)
        content = _plain_line(item.content)
        # 근거 줄이 항목의 말을 하나도 안 담으면 잘못 댄 줄입니다. 항목은 두고 근거만 뗍니다.
        supported = _supported_evidence(content, capped, context)
        unsupported += len(capped) - len(supported)
        adopted = _adopted_candidates(item.source_candidates, context)
        unmatched += len(item.source_candidates) - len(adopted)
        items.append(MeetingItem(content=content, evidence=supported, source_candidates=adopted))
    context.metrics.count_dropped(unknown, duplicated, overflowed, unsupported)
    excess = len(parsed.items) - len(kept)
    if unknown or duplicated or overflowed or unsupported or excess or unmatched:
        logger.warning(
            "버린 것이 있습니다: section=%s run_key=%s "
            "unknown=%d duplicated=%d overflowed=%d unsupported=%d items_over=%d "
            "unmatched_candidates=%d",
            key,
            context.run_key,
            unknown,
            duplicated,
            overflowed,
            unsupported,
            excess,
            unmatched,
        )
    return tuple(items)


_LINE_MARKUP = re.compile(r"^\s*(?:#+\s*|[-*•]\s+|\d+[.)]\s+)")
"""항목 앞에 붙는 목록 기호·번호·제목 표시입니다. 화면이 목록을 따로 그리므로 여기서 벗깁니다."""


def _plain_line(content: str) -> str:
    """항목 본문을 기호 없는 한 줄로 만듭니다. 모델에게 형식을 시키는 대신 코드가 맞춥니다."""
    lines = [_LINE_MARKUP.sub("", line).strip() for line in content.splitlines()]
    return " ".join(line for line in lines if line)


def _supported_evidence(
    content: str, evidence: tuple[str, ...], context: AnalysisContext
) -> tuple[str, ...]:
    """본문 표가 없으면 대조하지 않습니다 — 없는 것을 근거로 버리면 안 됩니다."""
    texts = context.segment_texts
    return tuple(
        segment_id
        for segment_id in evidence
        if segment_id not in texts or is_supported(content, texts[segment_id])
    )


def _adopted_candidates(
    numbers: list[int], context: AnalysisContext
) -> tuple[SourceCandidate, ...]:
    """모델이 답한 후보 번호를 채택 출처로 되돌립니다.

    **표에 없는 번호는 버립니다.** 원장을 안 실은 실행에서도 모델이 번호를 지어낼 수 있고,
    그대로 내보내면 heymoa-server가 없는 후보를 가리키는 링크를 저장합니다.
    """
    table = context.candidates
    # **원장에 실린 순서로 냅니다.** 모델이 답한 순서를 그대로 쓰면 같은 입력에서 순서가
    # 흔들려 server가 저장한 링크를 비교할 수 없습니다.
    return tuple(
        found
        for number in sorted(dict.fromkeys(numbers))
        if (found := table.item_at(number)) is not None
    )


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
        "run_name": node_name(key),
        "metadata": {"section": key, "attempt": attempt, "run_key": run_key},
        "tags": [f"section:{key}"],
    }
