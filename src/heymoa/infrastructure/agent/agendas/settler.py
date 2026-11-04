import asyncio
import logging
import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import ValidationError

from heymoa.application.dto.agendas import SettleAnswerDto, SettleRequestDto
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.agent.agendas.model_io import (
    SettleOutput,
    SettlePhrases,
    render_settle_request,
)
from heymoa.infrastructure.llm.failures import FailureKind, check_blocked_output, translate
from heymoa.infrastructure.llm.prompt_cache import cache_key
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ABORTED, ERROR, MODEL, OK, measure
from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver
from heymoa.infrastructure.policies.live import configured_model_version

__all__ = ["LangChainAgendaSettler"]

logger = logging.getLogger(__name__)

_INPUT_SLOT = "input"
_LABEL = re.compile(r"P\d{1,6}")
_TRANSIENT = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
    }
)


class _EmptyReason(StrEnum):
    """답을 버린 까닭입니다. 응답 본문은 남기지 않으므로 이것이 원인을 가르는 유일한 단서입니다."""

    PARSE_FAILED = "parse_failed"
    NO_MEMBERS = "no_members"
    UNKNOWN_PROPOSALS = "unknown_proposals"
    READER_REJECTED = "reader_rejected"


@dataclass(frozen=True)
class _EmptyAnswer:
    reason: _EmptyReason
    output_tokens: int | None


class LangChainAgendaSettler:
    """안건 확정 호출입니다. 회의 중과 회의 뒤의 호출 사양과 출력 변환을 주입받습니다."""

    def __init__(
        self,
        spec: MeetingCall,
        policy: AgendaSettlePolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        phrases: SettlePhrases,
        *,
        call_site: str,
        references: UnknownReferenceObserver | None = None,
        call_limit: AbstractAsyncContextManager[object] | None = None,
        answer_reader: Callable[[SettleOutput, SettleRequestDto], SettleAnswerDto] = (
            SettleOutput.to_answer
        ),
    ) -> None:
        self._spec = spec
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._phrases = phrases
        self._call_site = call_site
        self._references = references or UnknownReferenceObserver()
        self._references.register_call(call_site)
        self._call_limit = call_limit if call_limit is not None else nullcontext()
        self._answer_reader = answer_reader

    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        rendered = render_settle_request(request, self._phrases)
        transient: Exception | None = None
        for attempt in range(1, self._policy.empty_attempts + 1):
            try:
                answer = await self._call_model(rendered, request, run_key)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if translate(error).kind is FailureKind.MODERATION_BLOCKED:
                    logger.error(
                        "안건 확정 제공사 차단: run_key=%s call=%s error_type=MODERATION_BLOCKED",
                        run_key,
                        self._call_site,
                    )
                    raise MeetingModelBlockedError("제공사가 안건 확정을 차단했습니다.") from None
                if translate(error).kind not in _TRANSIENT:
                    raise
                logger.warning("안건 확정 일시 실패: run_key=%s attempt=%s", run_key, attempt)
                transient = error
                continue
            transient = None
            # 안건이 비어도 소속이 오면 「아직 안건 없음」이라는 정상 답입니다
            if not isinstance(answer, _EmptyAnswer):
                return answer
            logger.warning(
                "안건 확정 빈 답: run_key=%s attempt=%s reason=%s output_tokens=%s",
                run_key,
                attempt,
                answer.reason,
                answer.output_tokens,
            )
        # 마지막 시도까지 장애였으면 빈 답이 아니라 실패입니다
        if transient is not None:
            raise LiveModelRetryableError("안건 확정이 일시 장애로 끝났습니다") from transient
        return None

    async def _call_model(
        self, rendered: str, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | _EmptyAnswer:
        with measure("agenda_settle", run_key) as metrics:
            try:
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, run_key)
                raw = response.get("raw") if isinstance(response, dict) else None
                usage = getattr(raw, "usage_metadata", None)
                metrics.record_usage(usage, getattr(raw, "id", None))
                answer = self._read_answer(response, request)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception:
                metrics.outcome = ERROR
                raise
            if isinstance(answer, _EmptyReason):
                metrics.outcome = ERROR
                return _EmptyAnswer(answer, _output_tokens(usage))
            metrics.outcome = OK
            metrics.mark_output()
        return answer

    def _read_answer(
        self, response: Any, request: SettleRequestDto
    ) -> SettleAnswerDto | _EmptyReason:
        output = _parse_output(response)
        if output is None:
            return _EmptyReason.PARSE_FAILED
        if not output.members:
            return _EmptyReason.NO_MEMBERS
        if unknown := output.unknown_proposals(request):
            self._references.report_unknown(self._call_site)
            logger.warning(
                "안건 확정 없는 명제 번호: call=%s count=%s labels=%s",
                self._call_site,
                len(unknown),
                ",".join(_label_shape(label) for label in unknown[:10]),
            )
            # 쓸 소속이 하나도 없을 때만 빈 답으로 보고 다시 부릅니다
            if len(unknown) == len(output.members):
                return _EmptyReason.UNKNOWN_PROPOSALS
        try:
            return self._answer_reader(output, request)
        except ValueError:
            return _EmptyReason.READER_REJECTED

    async def _invoke(self, rendered: str, run_key: str) -> Any:
        model = self._models.chat_model(self._spec, max_retries=0)
        config: RunnableConfig = merge_configs(
            ensure_config(),
            {"run_name": "agenda-settle", "metadata": {"run_key": run_key}},
        )
        prompt = await self._prompts.resolve(self._spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {"name": SettleOutput.__name__, "schema": SettleOutput.model_json_schema()},
            method="json_schema",
            include_raw=True,
            prompt_cache_key=cache_key(
                self._call_site, configured_model_version(self._spec), prompt.version, run_key
            ),
        )
        messages = assemble(
            prompt.text, {_INPUT_SLOT: rendered}, filled_as=HumanMessage, trailing=HumanMessage
        )
        async with self._call_limit, asyncio.timeout(self._spec.timeout_seconds):
            return await call_linked(runnable, prompt, *messages, (), config)


def _parse_output(response: Any) -> SettleOutput | None:
    """구조화 출력을 읽습니다. 못 읽으면 None 이고 부르는 쪽이 빈 답처럼 다시 부릅니다."""
    raw = response.get("raw") if isinstance(response, dict) else None
    check_blocked_output(raw)
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, dict):
        try:
            parsed = SettleOutput.model_validate(parsed)
        except ValidationError:
            return None
    return parsed if isinstance(parsed, SettleOutput) else None


def _output_tokens(usage: Any) -> int | None:
    tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
    return tokens if isinstance(tokens, int) else None


def _label_shape(label: str) -> str:
    """번호 모양이면 그대로, 아니면 길이만 냅니다. 모델이 번호 자리에 회의 본문을 적기도 합니다."""
    return label if _LABEL.fullmatch(label) else f"<{len(label)}자>"
