import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, nullcontext
from typing import Any

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingCall,
    require_input_budget,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.llm.gateway.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts.localized_schema import localize_schema, restore_labels
from heymoa.infrastructure.llm.prompts.source import PromptSource, call_linked
from heymoa.infrastructure.llm.prompts.template import assemble
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.structured import read_structured
from heymoa.infrastructure.observability import (
    ABORTED,
    ERROR,
    MODEL,
    OK,
    measure,
)

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

__all__ = ["MeetingModelCall"]

logger = logging.getLogger(__name__)


class MeetingModelCall:
    """회의 분석의 모델 호출 하나를 끝까지 돌립니다.

    입력 예산 확인, 프롬프트 해석, 구조화 바인딩, 동시 실행·시간 상한, 재시도, 판독과 사용량
    집계, 차단 번역까지 맡습니다. 출력 변환도 재시도 안에서 돌립니다.
    """

    def __init__(
        self,
        policy: MeetingAnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        *,
        call_limit: AbstractAsyncContextManager[object] | None = None,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Args:
        labels: 영어 회의에서 출력 스키마의 라벨을 바꿔 끼울 문구입니다. 한국어 회의면 None 입니다.
        """
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._labels = labels
        self._call_limit = call_limit if call_limit is not None else nullcontext()

    async def generate[T: BaseModel, R](
        self,
        rendered: str,
        spec: MeetingCall,
        schema: type[T],
        region: AnalysisRegion,
        run_id: Tsid,
        call: str,
        convert: Callable[[T], R],
    ) -> R:
        """모델을 불러 구조화 출력을 받고 `convert` 로 바꾼 결과를 돌려줍니다.

        Args:
            call: 호출 하나의 이름입니다. 지표와 trace 가 한 영역 안의 호출을 이것으로 가릅니다.
        """
        localized = (
            localize_schema(schema.__name__, schema.model_json_schema(), self._labels)
            if self._labels is not None
            else None
        )
        with measure(f"meeting_{call}", str(run_id)) as metrics:
            try:
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    result = await self._invoke(
                        rendered,
                        spec,
                        schema,
                        region,
                        call,
                        run_id,
                        _output_reader(schema, convert, metrics.record_usage, localized=localized),
                        output_schema=localized,
                    )
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
                if translate(error).kind is FailureKind.MODERATION_BLOCKED:
                    metrics.outcome = ERROR
                    logger.error(
                        "회의 분석 제공사 차단: run_id=%s region=%s call=%s "
                        "error_type=MODERATION_BLOCKED",
                        run_id,
                        region.value,
                        call,
                    )
                    raise MeetingModelBlockedError("제공사가 회의 분석을 차단했습니다.") from None
                logger.warning(
                    "회의 영역 생성 실패: run_id=%s region=%s call=%s error_type=%s %s",
                    run_id,
                    region.value,
                    call,
                    type(error).__name__,
                    failure_where(error),
                )
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
            return result

    async def _invoke[R](
        self,
        rendered: str,
        spec: MeetingCall,
        schema: type[BaseModel],
        region: AnalysisRegion,
        call: str,
        run_id: Tsid,
        read_output: Callable[[Any], R],
        *,
        output_schema: dict[str, Any] | None = None,
    ) -> R:
        model = self._models.chat_model(spec, max_retries=0)
        config = _call_config(run_id, region, call)
        prompt = await self._prompts.resolve(spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {
                "name": schema.__name__,
                "schema": output_schema
                if output_schema is not None
                else schema.model_json_schema(),
            },
            method="json_schema",
            include_raw=True,
        )
        messages = assemble(prompt.text, {INPUT_SLOT: rendered}, trailing=HumanMessage)

        async def invoke() -> R:
            async with self._call_limit, asyncio.timeout(spec.timeout_seconds):
                response = await call_linked(runnable, prompt, *messages, (), config)
            return read_output(response)

        return await self._retry(invoke, run_id, region, call)

    async def _retry[R](
        self,
        invoke: Callable[[], Awaitable[R]],
        run_id: Tsid,
        region: AnalysisRegion,
        call: str,
    ) -> R:
        retry = self._policy.retry
        for attempt in range(1, retry.max_attempts + 1):
            try:
                return await invoke()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                failure = translate(error)
                if attempt >= retry.max_attempts or failure.kind not in _RETRYABLE_FAILURES:
                    raise
                delay = retry.delay(attempt)
                logger.warning(
                    "회의 모델 호출 재시도: run_id=%s region=%s call=%s "
                    "failure_kind=%s attempt=%s max_attempts=%s",
                    run_id,
                    region.value,
                    call,
                    failure.kind.value,
                    attempt,
                    retry.max_attempts,
                )
                await asyncio.sleep(delay)
        raise AssertionError("회의 모델 retry 반복문이 결과 없이 끝났습니다")


_RETRYABLE_FAILURES = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
        FailureKind.OUTPUT_INVALID,
    }
)


def _call_config(run_id: Tsid, region: AnalysisRegion, call: str) -> RunnableConfig:
    return merge_configs(
        ensure_config(),
        {
            "run_name": f"generate-meeting-{call}",
            "metadata": {"run_key": str(run_id), "region": region.value},
        },
    )


def _output_reader[T: BaseModel, R](
    schema: type[T],
    convert: Callable[[T], R],
    report_usage: Callable[[Any, str | None], None],
    *,
    localized: dict[str, Any] | None = None,
) -> Callable[[Any], R]:
    def read(response: Any) -> R:
        raw = response.get("raw") if isinstance(response, dict) else None
        report_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
        try:
            return convert(_validate(read_structured(response), schema, localized=localized))
        except ValueError as error:
            raise OutputParserException("회의 모델 출력을 검증하지 못했습니다.") from error

    return read


def _validate[T: BaseModel](
    parsed: object, schema: type[T], *, localized: dict[str, Any] | None = None
) -> T:
    if isinstance(parsed, dict):
        if localized is not None:
            parsed = restore_labels(parsed, schema.model_json_schema(), localized)
        parsed = schema.model_validate(parsed)
    if isinstance(parsed, schema):
        return parsed
    raise ValueError("요청 영역의 구조화 출력이 누락되었습니다")
