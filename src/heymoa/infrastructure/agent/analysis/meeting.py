import asyncio
import logging
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraft,
    AgendaReadingDraft,
    AgendaReadingInput,
    DecisionSynthesisDraft,
    DecisionSynthesisInput,
    ReconciliationDraft,
    ReconciliationInput,
)
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDrafts, AssignmentInput
from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDrafts,
    ProjectRelationInput,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDrafts,
    RelationDrafts,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryDrafts, SummaryInput
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.judgement import KindCriteria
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
    render_segmentation,
    render_synthesis,
    segmentation_output,
    synthesis_output,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import EvaluationOutput, RelationOutput
from heymoa.infrastructure.agent.analysis.outputs.project_relation import ProjectRelationOutput
from heymoa.infrastructure.agent.analysis.outputs.summary import build_summary_output
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts import PerRun, PromptSource, Stable, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import Sections, assemble, assemble_input_first
from heymoa.infrastructure.observability import (
    ABORTED,
    ERROR,
    MODEL,
    OK,
    Callbacks,
    measure,
)
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.rendering.meeting import render_meeting, render_rubric
from heymoa.infrastructure.rendering.meeting_assignments import render_assignment_input
from heymoa.infrastructure.rendering.meeting_project_relations import (
    render_project_relation_input,
)
from heymoa.infrastructure.rendering.meeting_summary import render_summary_input

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

_CORRECTION = (
    "직전에 이 입력으로 쓴 요약이 검증 규칙에 걸려 쓰이지 못했습니다: {rule}\n"
    "이 규칙을 지켜 요약 전체를 다시 써 주세요."
)
"""걸린 규칙을 모델에게 옮기는 틀입니다. 지시와 입력 뒤에 붙어 앞부분의 캐시를 그대로 씁니다.

요약 지시(프롬프트)가 아니라 다시 만들기의 일부라 프롬프트 정책에 두지 않습니다."""

__all__ = ["LangChainMeetingGenerator"]

type _Layout = Callable[[str, Sections], tuple[Stable, PerRun]]
"""지시와 입력을 메시지로 늘어놓는 순서입니다."""


def _instructions_first(text: str, sections: Sections) -> tuple[Stable, PerRun]:
    return assemble(text, sections, trailing=HumanMessage)


logger = logging.getLogger(__name__)


class LangChainMeetingGenerator:
    def __init__(
        self,
        policy: MeetingAnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        callbacks: Callbacks = list,
        observer: MeetingAnalysisObserver | None = None,
        *,
        decision: KindCriteria | None = None,
    ) -> None:
        """`decision` 은 고정 루브릭이 결정의 정의로 싣는 실시간 판정의 기준입니다. 루브릭을 켜면 필요합니다."""
        self._policy = policy
        self._observer = observer
        self._models = models
        self._prompts = prompts
        self._callbacks = callbacks
        self._summary_output = build_summary_output(policy.summary_limits)
        self._meeting_layout: _Layout = (
            assemble_input_first if policy.shared_input_first else _instructions_first
        )
        """관계·평가는 같은 회의 입력을 나눕니다. 나머지 호출은 입력이 저마다라 지시가 앞에 섭니다."""
        self._evaluation_layout = self._rubric_layout(decision)

    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationDrafts:
        if region is AnalysisRegion.RELATIONS:
            relations = await self._generate(
                render_meeting(inputs),
                self._policy.relations,
                RelationOutput,
                region,
                run_id,
                "relations",
                layout=self._meeting_layout,
            )
            return relations.to_drafts()
        if region is AnalysisRegion.EVALUATION:
            evaluation = await self._generate(
                render_meeting(inputs),
                self._policy.evaluation,
                EvaluationOutput,
                region,
                run_id,
                "evaluation",
                layout=self._evaluation_layout,
            )
            return evaluation.to_drafts()
        raise ValueError("요약은 클러스터를 받아 따로 생성합니다")

    def _rubric_layout(self, decision: KindCriteria | None) -> _Layout:
        """고정 루브릭을 켜면 평가 지시 뒤에 루브릭을 붙입니다. 끄면 관계와 같은 배치 그대로입니다."""
        evaluation = self._policy.evaluation
        if not evaluation.fixed_rubric:
            return self._meeting_layout
        if decision is None:
            raise ValueError("고정 루브릭에는 결정 정의가 필요합니다")
        rubric = render_rubric(evaluation.rubric, decision)
        layout = self._meeting_layout
        return lambda text, sections: layout(f"{text.rstrip()}\n\n{rubric}", sections)

    async def generate_assignments(self, inputs: AssignmentInput, run_id: Tsid) -> AssignmentDrafts:
        assignments = await self._generate(
            render_assignment_input(inputs),
            self._policy.assignments,
            AssignmentOutput,
            AnalysisRegion.RELATIONS,
            run_id,
            "assignments",
        )
        return assignments.to_drafts()

    async def generate_project_relations(
        self, inputs: ProjectRelationInput, run_id: Tsid
    ) -> ProjectRelationDrafts:
        relations = await self._generate(
            render_project_relation_input(inputs),
            self._policy.project_relations,
            ProjectRelationOutput,
            AnalysisRegion.RELATIONS,
            run_id,
            "project_relations",
        )
        return relations.to_drafts()

    async def generate_summary(
        self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
    ) -> SummaryDrafts:
        history = () if correction is None else (HumanMessage(_CORRECTION.format(rule=correction)),)
        summary = await self._generate(
            render_summary_input(inputs),
            self._policy.summary,
            self._summary_output,
            AnalysisRegion.SUMMARY,
            run_id,
            "summary",
            history,
        )
        return summary.to_drafts()

    async def segment_agendas(
        self, proposals: tuple[MeetingProposal, ...], run_id: Tsid
    ) -> tuple[AgendaDraft, ...]:
        segments = await self._generate(
            render_segmentation(proposals),
            self._policy.agenda_segmentation,
            segmentation_output(len(proposals)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_segmentation",
        )
        return segments.to_drafts()

    async def read_agenda(self, inputs: AgendaReadingInput, run_id: Tsid) -> AgendaReadingDraft:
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
        self, inputs: DecisionSynthesisInput, run_id: Tsid
    ) -> DecisionSynthesisDraft:
        cap = self._policy.agenda_summary.max_lead_decisions
        synthesis = await self._generate(
            render_synthesis(inputs, cap),
            self._policy.decision_synthesis,
            synthesis_output(len(inputs.proposals), cap),
            AnalysisRegion.SUMMARY,
            run_id,
            "decision_synthesis",
        )
        return synthesis.to_draft()

    async def reconcile_conclusions(
        self, inputs: ReconciliationInput, run_id: Tsid
    ) -> ReconciliationDraft:
        reconciliation = await self._generate(
            render_reconciliation(inputs),
            self._policy.agenda_reconciliation,
            reconciliation_output(sum(len(piece) for piece in inputs.pieces)),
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
        *,
        layout: _Layout = _instructions_first,
    ) -> T:
        """`call` 은 호출 하나의 이름입니다. 한 영역 안의 호출 여럿을 지표·trace 가 이것으로 가릅니다."""
        callbacks = self._callbacks()
        with measure(f"meeting_{call}", str(run_id), callbacks) as metrics:
            try:
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    response = await self._invoke(
                        rendered, spec, schema, region, call, run_id, callbacks, history, layout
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
            finally:
                if self._observer is not None:
                    self._observer.report_call(region, call, metrics)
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
        callbacks: list[Any],
        history: Sequence[AnyMessage],
        layout: _Layout,
    ) -> Any:
        # SDK가 숨겨서 반복하지 않게 하고, YAML에 드러난 예산만 사용합니다.
        model = self._models.chat_model(spec, max_retries=0)
        # 그래프 노드 안에서 불리면 노드의 실행 아래로 이어 붙여 trace 가 한 그루로 남습니다.
        config: RunnableConfig = merge_configs(
            ensure_config(),
            {
                "callbacks": callbacks,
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
        messages = layout(prompt.text, {INPUT_SLOT: rendered})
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
