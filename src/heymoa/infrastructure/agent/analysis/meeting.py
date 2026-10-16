import asyncio
import logging
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AnyMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingDraftDto,
    AgendaReadingInputDto,
    DecisionSynthesisDraftDto,
    DecisionSynthesisInputDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
)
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
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingCall,
    require_input_budget,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.agent.analysis.agenda import (
    reading_output,
    reconciliation_output,
    render_reading,
    render_reconciliation,
    render_synthesis,
    synthesis_output,
)
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
    link_verify_output,
    render_agenda_link,
    render_link_candidates,
    render_link_verify,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.project_relation import ProjectRelationOutput
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.llm.failures import FailureKind, translate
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
from heymoa.infrastructure.rendering.meeting_project_relations import (
    render_project_relation_input,
)
from heymoa.infrastructure.rendering.meeting_summary import (
    render_agenda_prose,
    render_meeting_overview,
)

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
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        assignments = await self._generate(
            render_assignment_input(inputs),
            self._policy.assignments,
            AssignmentOutput,
            AnalysisRegion.ITEM_ENRICHMENT,
            run_id,
            "assignments",
        )
        return assignments.to_drafts()

    async def generate_project_relations(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> ProjectRelationDraftsDto:
        relations = await self._generate(
            render_project_relation_input(inputs),
            self._policy.project_relations,
            ProjectRelationOutput,
            AnalysisRegion.RELATIONS,
            run_id,
            "project_relations",
        )
        return relations.to_drafts()

    async def propose_links(
        self, inputs: LinkCandidateInputDto, run_id: Tsid
    ) -> tuple[LinkHypothesisDraftDto, ...]:
        proposed = await self._generate(
            render_link_candidates(inputs),
            self._policy.meeting_links.candidate,
            link_candidate_output(len(inputs.proposals), len(inputs.past)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_candidate",
        )
        return proposed.to_drafts()

    async def verify_links(
        self, inputs: LinkVerifyInputDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        verified = await self._generate(
            render_link_verify(inputs),
            self._policy.meeting_links.verify,
            link_verify_output(len(inputs.hypotheses)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_verify",
        )
        return verified.to_drafts()

    async def link_agendas(
        self, inputs: AgendaLinkInputDto, run_id: Tsid
    ) -> tuple[AgendaLinkDraftDto, ...]:
        linked = await self._generate(
            render_agenda_link(inputs),
            self._policy.meeting_links.agenda,
            agenda_link_output(len(inputs.heres), len(inputs.pool)),
            AnalysisRegion.RELATIONS,
            run_id,
            "agenda_link",
        )
        return linked.to_drafts()

    async def read_prose(self, inputs: AgendaReadingInputDto, run_id: Tsid) -> AgendaProseDraftDto:
        output = await self._generate(
            render_agenda_prose(inputs),
            self._policy.agenda_prose,
            prose_output(len(inputs.proposals)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_prose",
        )
        return output.to_draft()

    async def write_overview(
        self, inputs: MeetingOverviewInputDto, run_id: Tsid
    ) -> MeetingOverviewDraftDto:
        output = await self._generate(
            render_meeting_overview(inputs),
            self._policy.meeting_overview,
            MeetingOverviewOutput,
            AnalysisRegion.SUMMARY,
            run_id,
            "meeting_overview",
        )
        return output.to_draft()

    async def read_agenda(
        self, inputs: AgendaReadingInputDto, run_id: Tsid
    ) -> AgendaReadingDraftDto:
        reading = await self._generate(
            render_reading(inputs),
            self._policy.agenda_reading,
            reading_output(len(inputs.proposals)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_reading",
        )
        return reading.to_draft()

    async def synthesize_decisions(
        self, inputs: DecisionSynthesisInputDto, run_id: Tsid
    ) -> DecisionSynthesisDraftDto:
        cap = self._policy.agenda_summary.max_lead_decisions
        synthesis = await self._generate(
            render_synthesis(inputs, cap),
            self._policy.decision_synthesis,
            synthesis_output(len(inputs.proposals), cap, len(inputs.topics)),
            AnalysisRegion.SUMMARY,
            run_id,
            "decision_synthesis",
        )
        return synthesis.to_draft()

    async def reconcile_conclusions(
        self, inputs: ReconciliationInputDto, run_id: Tsid
    ) -> ReconciliationDraftDto:
        reconciliation = await self._generate(
            render_reconciliation(inputs),
            self._policy.agenda_reconciliation,
            reconciliation_output(len(inputs.conclusions)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_reconciliation",
        )
        return reconciliation.to_draft()

    async def _generate[T: BaseModel](
        self,
        rendered: str,
        spec: MeetingCall,
        schema: type[T],
        region: AnalysisRegion,
        run_id: Tsid,
        call: str,
        history: Sequence[AnyMessage] = (),
    ) -> T:
        """`call` 은 호출 하나의 이름입니다. 한 영역 안의 호출 여럿을 지표·trace 가 이것으로 가릅니다."""
        with measure(f"meeting_{call}", str(run_id)) as metrics:
            try:
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    response = await self._invoke(
                        rendered, spec, schema, region, call, run_id, history
                    )
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
                result = _parse(response, schema)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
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

    async def _invoke(
        self,
        rendered: str,
        spec: MeetingCall,
        schema: type[BaseModel],
        region: AnalysisRegion,
        call: str,
        run_id: Tsid,
        history: Sequence[AnyMessage],
    ) -> Any:
        # SDK가 숨겨서 반복하지 않게 하고, YAML에 드러난 예산만 사용합니다.
        model = self._models.chat_model(spec, max_retries=0)
        config: RunnableConfig = merge_configs(
            ensure_config(),
            {
                "run_name": f"generate-meeting-{call}",
                "metadata": {"run_key": str(run_id), "region": region.value},
            },
        )
        prompt = await self._prompts.resolve(spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {"name": schema.__name__, "schema": schema.model_json_schema()},
            method="json_schema",
            include_raw=True,
        )
        messages = assemble(prompt.text, {INPUT_SLOT: rendered}, trailing=HumanMessage)
        retry = self._policy.retry
        for attempt in range(1, retry.max_attempts + 1):
            try:
                async with asyncio.timeout(spec.timeout_seconds):
                    return await call_linked(runnable, prompt, *messages, history, config)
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
    }
)


def _parse[T: BaseModel](response: Any, schema: type[T]) -> T:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(response, dict) and response.get("parsing_error") is not None:
        raise ValueError("영역 구조화 출력을 읽지 못했습니다")
    if isinstance(parsed, dict):
        parsed = schema.model_validate(parsed)
    if isinstance(parsed, schema):
        return parsed
    raise ValueError("요청 영역의 구조화 출력이 누락되었습니다")
