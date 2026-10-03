"""회의 분석 workflow의 케이스 로더와 실행기입니다."""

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
from benchmarks.meeting.cases import MeetingCase, load_cases
from benchmarks.meeting.run import RegionOutcome, analyze_meeting
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.infrastructure.llm.prompts import StaticPrompts


def load_meeting_cases(dataset: str, root: Path) -> CaseSet[MeetingCase]:
    card = load_card(dataset, root=root)
    cases = load_cases(root / "samples" / card.name)
    return CaseSet(Origin.SAMPLES.value, tuple(cases.items()))


class MeetingAdapter:
    """회의 케이스에서 요청한 분석 영역을 한 번에 생성합니다."""

    def __init__(self, workflow: Workflow, regions: frozenset[AnalysisRegion]) -> None:
        self._workflow = workflow
        self._regions = regions

    async def rows(self, cases: CaseSet[MeetingCase], run: RunContext) -> AsyncGenerator[Row]:
        prompts = StaticPrompts(run.policies.prompt_fallbacks)
        for case_id, case in cases.cases:
            row: Row = {
                "condition": run.condition,
                "case_id": case_id,
                "workflow": self._workflow.value,
            }
            yield row | await self._analyze(case, run, prompts)

    async def _analyze(self, case: MeetingCase, run: RunContext, prompts: StaticPrompts) -> Row:
        agendas: list[AgendaSummaryDto] = []
        try:
            outcomes = await analyze_meeting(
                case,
                self._regions,
                policies=run.policies,
                models=run.models,
                prompts=prompts,
                meeting=run.settings.meeting,
                report=lambda _run_id, summary: agendas.append(summary),
            )
        except Exception as error:  # noqa: BLE001 — 실패를 기록하고 다음 회의로 갑니다.
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}
        row = region_row(outcomes)
        return row | {"agenda": agenda_value(agendas[-1])} if agendas else row


def agenda_value(summary: AgendaSummaryDto) -> Row:
    """안건 요약의 단계별 대체 사유입니다. 대체 결과도 영역으로는 성공이라 채점 전에 이것부터 셉니다."""
    return {
        "segmentation": summary.segmentation,
        "readings": list(summary.readings),
        "synthesis": summary.synthesis,
        "split_conclusions": summary.split_conclusions,
        "reconciliations": list(summary.reconciliations),
        "changed_conclusions": summary.changed_conclusions,
        "dropped": asdict(summary.dropped),
    }


def region_row(outcomes: tuple[tuple[AnalysisRegion, RegionOutcome], ...]) -> Row:
    """영역 결과를 기록 한 줄에 넣고, 실패가 있으면 첫 사유를 대표 오류로 둡니다."""
    failures = [
        f"{region.value}: {outcome.code} {outcome.detail}"
        for region, outcome in outcomes
        if isinstance(outcome, RegionFailureDto)
    ]
    done: Row = {
        "ok": not failures,
        "regions": {region.value: _region_value(outcome) for region, outcome in outcomes},
    }
    return done | {"error": failures[0]} if failures else done


def _region_value(outcome: RegionOutcome) -> Row:
    """결과 버전을 빼 같은 녹음의 두 실행을 같게 둡니다."""
    if isinstance(outcome, RegionFailureDto):
        return {"failure": _to_json_value(outcome)}
    return {"result": _to_json_value(outcome.result)}


def _to_json_value(value: Any) -> Any:
    return json.loads(json.dumps(asdict(value), default=str, ensure_ascii=False))
