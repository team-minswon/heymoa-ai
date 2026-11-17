"""프로젝트 관계 workflow의 케이스 로더와 실행기입니다."""

import json
from collections.abc import AsyncGenerator, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import anyio

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.project.cases import RelationCase, load_relation_cases
from benchmarks.project.run import relate
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingLinker
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

_PROJECT_RUN_ID = Tsid(9)
"""요청 본문에 실리지 않아 카세트 키를 바꾸지 않는 프로젝트 실행 id입니다."""


def load_relation_case_set(dataset: str, root: Path) -> CaseSet[RelationCase]:
    card = load_card(dataset, root=root)
    cases = load_relation_cases(root / "samples" / card.name)
    return CaseSet(Origin.SAMPLES.value, tuple(cases.items()))


class ProjectRelationAdapter:
    """고정 승인 후보를 현재 운영의 관계 그래프로 실행합니다."""

    async def rows(self, cases: CaseSet[RelationCase], run: RunContext) -> AsyncGenerator[Row]:
        policies = run.policies
        generator = build_meeting_models(
            policies.meeting_analysis,
            run.models,
            StaticPrompts(policies.prompt_fallbacks),
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
            phrases=policies.phrases,
            call_limit=anyio.CapacityLimiter(
                policies.meeting_analysis.agenda_summary.max_concurrency
            ),
        )
        linker = LangGraphMeetingLinker(
            generator.links,
            _CollectedCandidates(),
            policies.meeting_analysis.meeting_links,
            policies.meeting_analysis.agenda_summary.max_concurrency,
        )
        for case_id, case in cases.cases:
            row: Row = {
                "condition": run.condition,
                "case_id": case_id,
                "workflow": Workflow.PROJECT_RELATION.value,
            }
            yield row | await _relate(case, linker)


class _CollectedCandidates:
    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        raise AssertionError("승인 후보는 케이스가 고정하므로 임베딩으로 다시 검색하지 않습니다")


async def _relate(case: RelationCase, linker: MeetingLinker) -> Row:
    try:
        report = await relate(case, linker, _PROJECT_RUN_ID)
    except Exception as error:  # noqa: BLE001 — 실패를 기록하고 다음 케이스로 갑니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    outcome: Row = _to_json_value(report)
    if report.failed:
        return {"ok": False, "error": f"관계 호출 {report.failed}건 실패"} | outcome
    return {"ok": True} | outcome


def _to_json_value(value: Any) -> Any:
    return json.loads(json.dumps(asdict(value), default=str, ensure_ascii=False))
