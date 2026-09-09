import asyncio
import logging
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy, require_input_budget
from heymoa.infrastructure.agent.analysis.meeting_output import EvaluationOutput, RelationOutput
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import (
    ABORTED,
    ERROR,
    MODEL,
    OK,
    Callbacks,
    measure,
)
from heymoa.infrastructure.rendering.meeting import render_meeting

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

__all__ = ["LangChainMeetingGenerator"]

logger = logging.getLogger(__name__)


class LangChainMeetingGenerator:
    def __init__(
        self,
        policy: MeetingAnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        callbacks: Callbacks = list,
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._callbacks = callbacks

    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationResult | EvaluationResult:
        callbacks = self._callbacks()
        with measure(f"meeting_{region.value.lower()}", str(run_id), callbacks) as metrics:
            try:
                rendered = render_meeting(inputs)
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, region, run_id, callbacks)
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
                result = _read_result(response, inputs, region)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
                logger.warning(
                    "회의 영역 생성 실패: run_id=%s region=%s error_type=%s",
                    run_id,
                    region.value,
                    type(error).__name__,
                )
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
            return result

    async def _invoke(
        self,
        rendered: str,
        region: AnalysisRegion,
        run_id: Tsid,
        callbacks: list[Any],
    ) -> Any:
        spec = (
            self._policy.relations
            if region is AnalysisRegion.RELATIONS
            else self._policy.evaluation
        )
        schema = RelationOutput if region is AnalysisRegion.RELATIONS else EvaluationOutput
        # 재생성은 새 실행의 책임입니다. SDK가 숨겨서 같은 호출을 반복하지 않습니다.
        model = self._models.chat_model(spec, max_retries=0)
        config: RunnableConfig = {
            "callbacks": callbacks,
            "run_name": f"generate-meeting-{region.value.lower()}",
            "metadata": {"run_key": str(run_id), "region": region.value},
        }
        async with asyncio.timeout(spec.timeout_seconds):
            prompt = await self._prompts.resolve(spec.prompt)
            config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
            return await call_linked(
                model.with_structured_output(
                    {"name": schema.__name__, "schema": schema.model_json_schema()},
                    method="json_schema",
                    include_raw=True,
                ),
                prompt,
                *assemble(prompt.text, {INPUT_SLOT: rendered}, trailing=HumanMessage),
                [],
                config,
            )


def _read_result(
    response: Any, inputs: MeetingInput, region: AnalysisRegion
) -> RelationResult | EvaluationResult:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(response, dict) and response.get("parsing_error") is not None:
        raise ValueError("영역 구조화 출력을 읽지 못했습니다")
    if isinstance(parsed, dict):
        schema = RelationOutput if region is AnalysisRegion.RELATIONS else EvaluationOutput
        parsed = schema.model_validate(parsed)
    if region is AnalysisRegion.RELATIONS and isinstance(parsed, RelationOutput):
        return parsed.to_result(inputs)
    if region is AnalysisRegion.EVALUATION and isinstance(parsed, EvaluationOutput):
        return parsed.to_result(inputs)
    raise ValueError("요청 영역의 구조화 출력이 누락되었습니다")
