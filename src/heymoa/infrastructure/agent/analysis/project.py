import asyncio
import logging
from collections.abc import Callable
from typing import Any, cast

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.links import CrossProjectLinks
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.project_analysis import (
    ProjectAnalysisPolicy,
    ProjectCall,
    require_input_budget,
)
from heymoa.infrastructure.agent.analysis.project_links_output import LinksOutput
from heymoa.infrastructure.agent.analysis.project_output import ComparisonOutput
from heymoa.infrastructure.agent.analysis.project_summary_output import SummaryOutput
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
from heymoa.infrastructure.rendering.project import render_project, render_projects

INPUT_SLOT = "input"
"""프롬프트가 분석 입력 JSON 을 끼울 슬롯 이름입니다. 슬롯이 없으면 지시 뒤 사람 메시지로 갑니다."""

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

    async def compare(self, inputs: ProjectInput, run_id: Tsid) -> ProjectComparison:
        return cast(
            ProjectComparison, await self._generate(inputs, ProjectPurpose.COMPARISON, run_id)
        )

    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        return cast(
            ProjectSummary,
            await self._generate(ProjectInput(project), ProjectPurpose.CONCEPT_SUMMARY, run_id),
        )

    async def link(self, inputs: ProjectInput, run_id: Tsid) -> CrossProjectLinks:
        return cast(
            CrossProjectLinks,
            await self._generate(inputs, ProjectPurpose.CROSS_PROJECT_LINKS, run_id),
        )

    async def _generate(
        self, inputs: ProjectInput, purpose: ProjectPurpose, run_id: Tsid
    ) -> ProjectComparison | ProjectSummary | CrossProjectLinks:
        callbacks = self._callbacks()
        with measure(f"project_{purpose.value.lower()}", str(run_id), callbacks) as metrics:
            try:
                rendered = _RENDERERS[purpose](inputs)
                require_input_budget(rendered, self._policy)
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, purpose, run_id, callbacks)
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
                result = _read_result(response, inputs, purpose)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
                logger.warning(
                    "프로젝트 분석 생성 실패: run_id=%s purpose=%s error_type=%s",
                    run_id,
                    purpose.value,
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
        purpose: ProjectPurpose,
        run_id: Tsid,
        callbacks: list[Any],
    ) -> Any:
        spec = _call_spec(self._policy, purpose)
        schema = _SCHEMAS[purpose]
        # 재생성은 새 실행의 책임입니다. SDK가 숨겨서 같은 호출을 반복하지 않습니다.
        model = self._models.chat_model(spec, max_retries=0)
        config: RunnableConfig = {
            "callbacks": callbacks,
            "run_name": f"generate-project-{purpose.value.lower()}",
            "metadata": {"run_key": str(run_id), "purpose": purpose.value},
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


_SCHEMAS: dict[ProjectPurpose, type[ComparisonOutput | SummaryOutput | LinksOutput]] = {
    ProjectPurpose.COMPARISON: ComparisonOutput,
    ProjectPurpose.CONCEPT_SUMMARY: SummaryOutput,
    ProjectPurpose.CROSS_PROJECT_LINKS: LinksOutput,
}
"""목적마다 출력 스키마 하나입니다. 새 목적은 여기와 아래 두 표에 한 줄씩입니다."""

_RENDERERS: dict[ProjectPurpose, Callable[[ProjectInput], str]] = {
    ProjectPurpose.COMPARISON: render_project,
    ProjectPurpose.CONCEPT_SUMMARY: render_project,
    ProjectPurpose.CROSS_PROJECT_LINKS: render_projects,
}


def _call_spec(policy: ProjectAnalysisPolicy, purpose: ProjectPurpose) -> ProjectCall:
    if purpose is ProjectPurpose.COMPARISON:
        return policy.comparison
    if purpose is ProjectPurpose.CROSS_PROJECT_LINKS:
        return policy.cross_project_links
    return policy.concept_summary


def _read_result(
    response: Any, inputs: ProjectInput, purpose: ProjectPurpose
) -> ProjectComparison | ProjectSummary | CrossProjectLinks:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(response, dict) and response.get("parsing_error") is not None:
        raise ValueError("프로젝트 구조화 출력을 읽지 못했습니다")
    if isinstance(parsed, dict):
        parsed = _SCHEMAS[purpose].model_validate(parsed)
    if isinstance(parsed, SummaryOutput):
        return parsed.to_result(inputs.project)
    if isinstance(parsed, ComparisonOutput | LinksOutput) and isinstance(parsed, _SCHEMAS[purpose]):
        return parsed.to_result(inputs)
    raise ValueError("요청 목적의 구조화 출력이 누락되었습니다")
