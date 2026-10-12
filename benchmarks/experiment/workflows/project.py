"""프로젝트 관계 workflow의 케이스 로더와 실행기입니다."""

import json
from collections.abc import AsyncGenerator
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.project.cases import RelationCase, load_relation_cases
from benchmarks.project.run import relate
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.llm.prompts import StaticPrompts

_PROJECT_RUN_ID = Tsid(9)
"""요청 본문에 실리지 않아 카세트 키를 바꾸지 않는 프로젝트 실행 id입니다."""


def load_relation_case_set(dataset: str, root: Path) -> CaseSet[RelationCase]:
    card = load_card(dataset, root=root)
    cases = load_relation_cases(root / "samples" / card.name)
    return CaseSet(Origin.SAMPLES.value, tuple(cases.items()))


class ProjectRelationAdapter:
    """회의에서 프로젝트 관계 후보를 생성하고 선별합니다."""

    async def rows(self, cases: CaseSet[RelationCase], run: RunContext) -> AsyncGenerator[Row]:
        policies = run.policies
        generator = LangChainMeetingGenerator(
            policies.meeting_analysis,
            run.models,
            StaticPrompts(policies.prompt_fallbacks),
        )
        for case_id, case in cases.cases:
            row: Row = {
                "condition": run.condition,
                "case_id": case_id,
                "workflow": Workflow.PROJECT_RELATION.value,
            }
            yield row | await _relate(case, generator)


async def _relate(case: RelationCase, generator: LangChainMeetingGenerator) -> Row:
    try:
        screening = await relate(case, generator, _PROJECT_RUN_ID)
    except Exception as error:  # noqa: BLE001 — 실패를 기록하고 다음 케이스로 갑니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    outcome: Row = _to_json_value(screening)
    return {"ok": True} | outcome


def _to_json_value(value: Any) -> Any:
    return json.loads(json.dumps(asdict(value), default=str, ensure_ascii=False))
