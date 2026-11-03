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

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingCall,
    require_input_budget,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
    render_agenda_link,
    render_link_candidates,
    render_link_verify,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.llm.failures import (
    BLOCKED_FINISH_REASONS,
    FailureKind,
    GatewayStreamStoppedError,
    translate,
)
from heymoa.infrastructure.llm.localized_schema import localize_schema, restore_labels
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import (
    ABORTED,
    ERROR,
    MODEL,
    OK,
    measure,
)
from heymoa.infrastructure.rendering.meeting_assignments import render_assignment_input
from heymoa.infrastructure.rendering.meeting_relation_pairs import render_relation_pairs
from heymoa.infrastructure.rendering.meeting_summary import (
    SummaryPhrases,
    render_agenda_prose,
    render_meeting_overview,
)

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

__all__ = ["LangChainMeetingGenerator"]

logger = logging.getLogger(__name__)


class LangChainMeetingGenerator:
    """각 호출의 출력 변환도 같은 재시도·사용량 집계를 거쳐야 해서 한 어댑터에 둡니다."""

    def __init__(
        self,
        policy: MeetingAnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        *,
        summary: SummaryPhrases,
        call_limit: AbstractAsyncContextManager[object] | None = None,
        phrases: Mapping[str, str] | None = None,
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._summary = summary
        self._labels = (phrases or {}) if summary.language is Language.EN else None
        self._call_limit = call_limit if call_limit is not None else nullcontext()

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        return await self._generate(
            render_assignment_input(inputs),
            self._policy.assignments,
            AssignmentOutput,
            AnalysisRegion.ITEM_ENRICHMENT,
            run_id,
            "assignments",
            lambda output: output.to_drafts(),
        )

    async def propose_links(
        self, inputs: LinkCandidateInputDto, run_id: Tsid
    ) -> tuple[LinkHypothesisDraftDto, ...]:
        return await self._generate(
            render_link_candidates(inputs, labels=self._labels),
            self._policy.meeting_links.candidate,
            link_candidate_output(len(inputs.proposals), len(inputs.past)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_candidate",
            lambda output: output.to_drafts(),
        )

    async def verify_links(
        self, inputs: LinkVerifyInputDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        return await self._generate(
            render_link_verify(inputs, labels=self._labels),
            self._policy.meeting_links.verify,
            relation_pair_output(len(inputs.hypotheses)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_verify",
            lambda output: output.to_drafts(),
        )

    async def link_agendas(
        self, inputs: AgendaLinkInputDto, run_id: Tsid
    ) -> tuple[AgendaLinkDraftDto, ...]:
        return await self._generate(
            render_agenda_link(inputs, labels=self._labels),
            self._policy.meeting_links.agenda,
            agenda_link_output(inputs),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_link",
            lambda output: output.to_drafts(),
        )

    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        return await self._generate(
            render_relation_pairs(inputs, labels=self._labels),
            self._policy.meeting_links.pairs,
            relation_pair_output(len(inputs.pairs)),
            AnalysisRegion.RELATIONS,
            run_id,
            "relation_pairs",
            lambda output: output.to_drafts(),
        )

    async def read_prose(self, inputs: AgendaReadingInputDto, run_id: Tsid) -> AgendaProseDraftDto:
        return await self._generate(
            render_agenda_prose(inputs, self._summary),
            self._policy.agenda_prose,
            prose_output(len(inputs.proposals)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_prose",
            lambda output: output.to_draft(self._summary.language),
        )

    async def write_overview(
        self, inputs: MeetingOverviewInputDto, run_id: Tsid
    ) -> MeetingOverviewDraftDto:
        return await self._generate(
            render_meeting_overview(inputs, self._summary),
            self._policy.meeting_overview,
            MeetingOverviewOutput,
            AnalysisRegion.SUMMARY,
            run_id,
            "overview",
            lambda output: output.to_draft(self._summary.language),
        )

    async def _generate[T: BaseModel, R](
        self,
        rendered: str,
        spec: MeetingCall,
        schema: type[T],
        region: AnalysisRegion,
        run_id: Tsid,
        call: str,
        convert: Callable[[T], R],
    ) -> R:
        """`call` 은 호출 하나의 이름입니다. 한 영역 안의 호출 여럿을 지표·trace 가 이것으로 가릅니다."""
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
        # SDK가 숨겨서 반복하지 않게 하고, YAML에 드러난 예산만 사용합니다.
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
                delay = min(
                    retry.initial_backoff_seconds * 2 ** (attempt - 1),
                    retry.max_backoff_seconds,
                )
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
        metadata = getattr(raw, "response_metadata", {})
        if any(
            metadata.get(key) in BLOCKED_FINISH_REASONS
            for key in ("finish_reason", "native_finish_reason")
        ):
            raise GatewayStreamStoppedError(
                finish_reason="content_filter", error_type=None, provider=None
            )
        try:
            if metadata.get("model_provider") == "openai" and metadata.get("status") != "completed":
                raise ValueError("회의 모델 응답이 끝까지 도착하지 않았습니다")
            return convert(_parse(response, schema, localized=localized))
        except ValueError as error:
            raise OutputParserException("회의 모델 출력을 검증하지 못했습니다.") from error

    return read


def _parse[T: BaseModel](
    response: Any, schema: type[T], *, localized: dict[str, Any] | None = None
) -> T:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(response, dict) and response.get("parsing_error") is not None:
        raise ValueError("영역 구조화 출력을 읽지 못했습니다")
    if isinstance(parsed, dict):
        if localized is not None:
            parsed = restore_labels(parsed, schema.model_json_schema(), localized)
        parsed = schema.model_validate(parsed)
    if isinstance(parsed, schema):
        return parsed
    raise ValueError("요청 영역의 구조화 출력이 누락되었습니다")
