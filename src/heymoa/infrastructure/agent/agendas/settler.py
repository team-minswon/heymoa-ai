import asyncio
import logging
from contextlib import AbstractAsyncContextManager, nullcontext
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import ValidationError

from heymoa.application.dto.agendas import SettleAnswerDto, SettleRequestDto
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.agent.agendas.model_io import (
    SettleOutput,
    render_settle_request,
    settle_output,
)
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ABORTED, ERROR, MODEL, OK, measure

__all__ = ["LangChainAgendaSettler"]

logger = logging.getLogger(__name__)

_INPUT_SLOT = "input"
_TRANSIENT = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
    }
)


class LangChainAgendaSettler:
    """안건 확정 호출 하나입니다. 회의 중과 회의 뒤가 호출 사양(`spec`)만 달리해 같은 것을 씁니다."""

    def __init__(
        self,
        spec: MeetingCall,
        policy: AgendaSettlePolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        *,
        call_limit: AbstractAsyncContextManager[object] | None = None,
    ) -> None:
        self._spec = spec
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._call_limit = call_limit if call_limit is not None else nullcontext()

    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        schema = settle_output(len(request.proposals))
        rendered = render_settle_request(request)
        transient: Exception | None = None
        for attempt in range(1, self._policy.empty_attempts + 1):
            try:
                output = await self._call_model(rendered, schema, run_key)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if translate(error).kind not in _TRANSIENT:
                    raise
                logger.warning("안건 확정 일시 실패: run_key=%s attempt=%s", run_key, attempt)
                transient = error
                continue
            transient = None
            # 안건이 비어도 소속이 오면 「아직 안건 없음」이라는 정상 답입니다
            if output is not None and output.members:
                return output.to_answer(request)
            logger.warning("안건 확정 빈 답: run_key=%s attempt=%s", run_key, attempt)
        # 마지막 시도까지 장애였으면 빈 답이 아니라 실패입니다
        if transient is not None:
            raise LiveModelRetryableError("안건 확정이 일시 장애로 끝났습니다") from transient
        return None

    async def _call_model(
        self, rendered: str, schema: type[SettleOutput], run_key: str
    ) -> SettleOutput | None:
        with measure("agenda_settle", run_key) as metrics:
            try:
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, schema, run_key)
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
        return _parse_output(response, schema)

    async def _invoke(self, rendered: str, schema: type[SettleOutput], run_key: str) -> Any:
        model = self._models.chat_model(self._spec, max_retries=0)
        config: RunnableConfig = merge_configs(
            ensure_config(),
            {"run_name": "agenda-settle", "metadata": {"run_key": run_key}},
        )
        prompt = await self._prompts.resolve(self._spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {"name": schema.__name__, "schema": schema.model_json_schema()},
            method="json_schema",
            include_raw=True,
        )
        messages = assemble(prompt.text, {_INPUT_SLOT: rendered}, trailing=HumanMessage)
        async with self._call_limit, asyncio.timeout(self._spec.timeout_seconds):
            return await call_linked(runnable, prompt, *messages, (), config)


def _parse_output(response: Any, schema: type[SettleOutput]) -> SettleOutput | None:
    """구조화 출력을 읽습니다. 못 읽으면 None 이고 부르는 쪽이 빈 답처럼 다시 부릅니다."""
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, dict):
        try:
            parsed = schema.model_validate(parsed)
        except ValidationError:
            return None
    return parsed if isinstance(parsed, SettleOutput) else None
