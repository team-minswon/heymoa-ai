import asyncio
import logging
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from pydantic import ValidationError

from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto
from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.project_analysis import (
    ProjectAnalysisPolicy,
    require_input_budget,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.project_analysis.references import (
    SummaryReading,
    to_summary_reading,
)
from heymoa.infrastructure.agent.analysis.outputs.project_summary import (
    ApprovedOnlySummaryOutput,
    SummaryOutput,
)
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import (
    ABORTED,
    ERROR,
    MODEL,
    OK,
    Callbacks,
    TurnMetrics,
    measure,
)
from heymoa.infrastructure.rendering.project import render_project

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

_PURPOSE = ProjectPurpose.CONCEPT_SUMMARY
"""지표·trace 이름에 싣는 목적입니다. 바깥과 묶인 이름이라 목적이 하나여도 그대로 둡니다."""

__all__ = ["LangChainProjectGenerator"]

logger = logging.getLogger(__name__)


class LangChainProjectGenerator:
    def __init__(
        self,
        policy: ProjectAnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        callbacks: Callbacks = list,
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._callbacks = callbacks

    async def summarize(self, project: ProjectSnapshotDto, run_id: Tsid) -> ProjectSummaryDto:
        callbacks = self._callbacks()
        with measure(f"project_{_PURPOSE.value.lower()}", str(run_id), callbacks) as metrics:
            try:
                schema = _schema_for(project)
                rendered = render_project(project)
                # 상한에 다가가는 것을 넘기 전에 보려고 매 실행에 남깁니다.
                logger.info(
                    "프로젝트 입력 크기: run_id=%s purpose=%s rendered=%s limit=%s",
                    run_id,
                    _PURPOSE.value,
                    len(rendered),
                    self._policy.max_input_characters,
                )
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, run_id, callbacks, schema)
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
                reading = _read_result(response, project, schema)
                _report_dropped(reading, run_id, metrics)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
                logger.warning(
                    "프로젝트 분석 생성 실패: run_id=%s purpose=%s error_type=%s reason=%s %s",
                    run_id,
                    _PURPOSE.value,
                    type(error).__name__,
                    _reason(error),
                    failure_where(error),
                )
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
            return reading.result

    async def _invoke(
        self, rendered: str, run_id: Tsid, callbacks: list[Any], schema: type[SummaryOutput]
    ) -> Any:
        spec = self._policy.concept_summary
        # 재생성은 새 실행의 책임입니다. SDK가 숨겨서 같은 호출을 반복하지 않습니다.
        model = self._models.chat_model(spec, max_retries=0)
        config: RunnableConfig = {
            "callbacks": callbacks,
            "run_name": f"generate-project-{_PURPOSE.value.lower()}",
            "metadata": {"run_key": str(run_id), "purpose": _PURPOSE.value},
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


def _reason(error: Exception) -> str:
    """거절 사유를 남깁니다. `INVALID_OUTPUT` 하나가 다섯 갈래를 덮어 로그로는 못 갈랐습니다.

    우리가 내는 `ValueError` 는 고정 문자열이라 사용자가 쓴 글이 안 실립니다. **`ValidationError`
    는 다릅니다** — Pydantic 이 거절한 입력을 메시지에 통째로 싣습니다 (rule `logging`).
    """
    if isinstance(error, ValidationError) or not isinstance(error, ValueError):
        return "없음"
    return str(error)


def _schema_for(project: ProjectSnapshotDto) -> type[SummaryOutput]:
    """설명이 없으면 설명 인용을 제시하지 않습니다. 제시하면 검증이 반드시 거절합니다."""
    return SummaryOutput if (project.description or "").strip() else ApprovedOnlySummaryOutput


def _report_dropped(reading: SummaryReading, run_id: Tsid, metrics: TurnMetrics) -> None:
    """버린 인용 수를 실행 지표에 더하고 사유를 경고로 남깁니다. 버린 것이 없으면 조용합니다.

    항목을 받치지 않는 인용은 `unsupported`, 입력에 없는 번호·revision 은 `unknown` 칸입니다.
    """
    if not reading.dropped:
        return
    unsupported = reading.unsupported
    metrics.count_dropped(len(reading.dropped) - unsupported, 0, 0, unsupported)
    logger.warning(
        "프로젝트 요약 인용 버림: run_id=%s purpose=%s dropped=%d reasons=%s",
        run_id,
        _PURPOSE.value,
        len(reading.dropped),
        ",".join(sorted(set(reading.dropped))),
    )


def _read_result(
    response: Any, project: ProjectSnapshotDto, schema: type[SummaryOutput]
) -> SummaryReading:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(response, dict) and response.get("parsing_error") is not None:
        raise ValueError("프로젝트 구조화 출력을 읽지 못했습니다")
    if isinstance(parsed, dict):
        parsed = schema.model_validate(parsed)
    if isinstance(parsed, schema):
        return to_summary_reading(project, parsed.to_draft())
    raise ValueError("요청 목적의 구조화 출력이 누락되었습니다")
