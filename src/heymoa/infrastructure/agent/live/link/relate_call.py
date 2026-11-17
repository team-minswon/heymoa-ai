"""실시간 관계의 후보별 검사표를 호출하고 일시 실패를 재시도합니다."""

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import ValidationError

from heymoa.application.dto.relations import (
    RelateAnswerDto,
    RelateRequestDto,
)
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.agent.live.link.relate_checks import (
    RelateChecks,
    project_checks,
    render_relate_request,
)
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompt_cache import cache_key
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ABORTED, ERROR, MODEL, OK, measure
from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver
from heymoa.infrastructure.policies.live import configured_model_version

__all__ = ["LangChainRelationLinker", "render_relate_request"]

logger = logging.getLogger(__name__)

_CACHE_CALL = "live-relate"

_TRANSIENT = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
    }
)


class LangChainRelationLinker:
    def __init__(
        self,
        spec: MeetingCall,
        attempts: int,
        models: ModelRegistry,
        prompts: PromptSource,
        references: UnknownReferenceObserver | None = None,
        *,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """
        Args:
            attempts: 못 읽은 답·일시 장애로 다시 부르는 횟수의 상한입니다(안건 확정과 같은 값).
        """
        self._spec = spec
        self._attempts = attempts
        self._models = models
        self._prompts = prompts
        self._references = references or UnknownReferenceObserver()
        self._references.register_call(_CACHE_CALL)
        self._labels = labels

    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        if not request.candidates:
            return RelateAnswerDto(())
        rendered = render_relate_request(request, labels=self._labels)
        transient: Exception | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                output = await self._call_model(rendered, run_key)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if translate(error).kind not in _TRANSIENT:
                    raise
                logger.warning("관계 호출 일시 실패: run_key=%s attempt=%s", run_key, attempt)
                transient = error
                continue
            transient = None
            if output is not None and output.has_unknown_numbers(request):
                self._references.report_unknown(_CACHE_CALL)
            elif output is not None:
                answer = project_checks(request, output)
                if answer is not None:
                    return answer
            logger.warning("관계 호출 빈 답: run_key=%s attempt=%s", run_key, attempt)
        if transient is not None:
            raise LiveModelRetryableError("관계 호출이 일시 장애로 끝났습니다") from transient
        return None

    async def _call_model(self, rendered: str, run_key: str) -> RelateChecks | None:
        with measure("live_relate", run_key) as metrics:
            try:
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, run_key)
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception:
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
        parsed = _read_parsed(response) if isinstance(response, dict) else None
        if isinstance(parsed, dict):
            try:
                parsed = RelateChecks.model_validate(parsed)
            except ValidationError:
                return (
                    None  # 스키마를 강제하지 않는 공급자의 어긋난 답은 못 읽은 답으로 다시 부릅니다
                )
        return parsed if isinstance(parsed, RelateChecks) else None

    async def _invoke(self, rendered: str, run_key: str) -> Any:
        model = self._models.chat_model(self._spec, max_retries=0)
        config: RunnableConfig = merge_configs(
            ensure_config(), {"run_name": "live-relate", "metadata": {"run_key": run_key}}
        )
        prompt = await self._prompts.resolve(self._spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {"name": "RelateOutput", "schema": RelateChecks.model_json_schema()},
            method="json_schema",
            include_raw=True,
            prompt_cache_key=cache_key(
                _CACHE_CALL, configured_model_version(self._spec), prompt.version, run_key
            ),
        )
        messages = assemble(
            prompt.text, {"input": rendered}, filled_as=HumanMessage, trailing=HumanMessage
        )
        async with asyncio.timeout(self._spec.timeout_seconds):
            return await call_linked(runnable, prompt, *messages, (), config)


def _read_parsed(response: dict[str, Any]) -> Any:
    """구조화 출력 결과에서 검사표로 읽을 답을 고릅니다.

    phase 가 붙은 응답이면 중간 메시지를 버리고 최종 답 메시지 하나만 읽습니다.
    phase 가 없는 응답은 구조화 파서가 읽은 값을 그대로 씁니다.
    """
    content = getattr(response.get("raw"), "content", None)
    blocks = (
        [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    )
    if not any("phase" in block for block in blocks):
        return response.get("parsed")
    return _read_final_answer(response["raw"], blocks)


def _read_final_answer(raw: Any, blocks: list[dict[str, Any]]) -> Any:
    """완료된 응답의 유일한 최종 답 메시지를 JSON 으로 읽고, 못 읽으면 None 을 돌려줍니다."""
    starts = [block for block in blocks if block.get("phase") == "final_answer"]
    finals = _final_answer_blocks(blocks)
    if (
        getattr(raw, "response_metadata", {}).get("status") != "completed"
        or any(block.get("type") == "refusal" for block in blocks)
        or len({block.get("id") or block.get("index") for block in starts}) != 1
        or any(block.get("type") != "text" for block in finals)
    ):
        return None
    try:
        return json.loads("".join(block["text"] for block in finals))
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def _final_answer_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """최종 답 메시지에 속한 블록을 순서대로 모읍니다.

    스트리밍에서는 메시지의 첫 블록에만 phase 가 붙으므로, 뒤 블록은 같은 메시지 id 일 때
    앞 블록의 phase 를 이어받습니다.
    """
    finals: list[dict[str, Any]] = []
    phase, owner = None, None
    for block in blocks:
        if "phase" in block:
            phase, owner = block["phase"], block.get("id")
        elif block.get("id") != owner:
            phase = None
        if phase == "final_answer":
            finals.append(block)
    return finals
