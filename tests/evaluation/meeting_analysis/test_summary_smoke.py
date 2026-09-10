"""회의 요약(SUMMARY 영역)이 실제 게이트웨이 모델을 지나 선별까지 통과하는지 보는 smoke 입니다.

입력은 관계 smoke 와 같은 fixture 여섯 회의이고, 운영 경로 그대로 RELATIONS → 그래프 → 묶음 →
SUMMARY 순으로 흘립니다(회의 하나에 모델 호출 둘). 판정은 하한선입니다 — 스키마가 받아들여지고
선별을 지나며, 상한을 넘는 묶음은 나뉘고, 헤드라인이 있습니다.

비율과 본문은 판정하지 않고 기록합니다. 관계 없는 묶음 비율(기준선 0.23, 실측 0.19–0.31)과
명제당 관계 수, 분할 결과, 헤드라인·리드·단락을 구형 overview 와 나란히
`.cache/eval/meeting_summary_smoke.json` 에 남깁니다. 상한 값을 조일 때 이 파일을 봅니다.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RelationDrafts
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSet,
    MeetingCluster,
    SummaryInput,
    SummaryResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_references import label_of, screen_relations
from heymoa.application.services.meeting_relation_graph import RelationGraph, build_relation_graph
from heymoa.application.services.meeting_summary_screening import screen_summary
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.analysis.loading import CASES as TRANSCRIPT_CASES
from tests.evaluation.conftest import Analyze
from tests.evaluation.execution import Once
from tests.evaluation.meeting_analysis.test_relations_smoke import CASES, IDS, load_input

RECORD_PATH = Path(__file__).resolve().parents[3] / ".cache/eval/meeting_summary_smoke.json"

pytestmark = pytest.mark.parametrize("path", CASES, ids=IDS)


@dataclass(frozen=True)
class SummaryRun:
    inputs: MeetingInput
    graph: RelationGraph
    clustering: ClusterSet
    """나누기 전 묶음입니다. 나눈 결과는 `result.clustering` 에 있습니다."""
    splittable: frozenset[int]
    result: SummaryResult

    def leftover(self) -> MeetingCluster | None:
        """관계 없는 명제를 모은 마지막 묶음입니다."""
        return next(
            (c for c in self.clustering.clusters if c.agenda is None and not c.relations), None
        )


@pytest.fixture(scope="session")
def policy() -> MeetingAnalysisPolicy:
    return load_policies().meeting_analysis


@pytest.fixture(scope="session")
def summary_once() -> Once[str, SummaryRun]:
    return Once()


@pytest.fixture(scope="session")
def record() -> Iterator[dict[str, Any]]:
    entries: dict[str, Any] = {}
    yield entries
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECORD_PATH.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")


async def _summarized(
    path: Path,
    generator: LangChainMeetingGenerator,
    policy: MeetingAnalysisPolicy,
    once: Once[str, SummaryRun],
) -> SummaryRun:
    inputs = load_input(path)

    async def run() -> SummaryRun:
        drafts = await generator.generate_region(inputs, AnalysisRegion.RELATIONS, Tsid(9))
        assert isinstance(drafts, RelationDrafts)
        graph = build_relation_graph(inputs, screen_relations(inputs, drafts).result, policy.graph)
        clustering = build_clusters(inputs, graph)
        splittable = frozenset(
            c.ordinal
            for c in clustering.clusters
            if len(c.members) > policy.summary_limits.max_cluster_members
        )
        summary_inputs = SummaryInput(inputs, graph.result, clustering, splittable)
        summary = await generator.generate_summary(summary_inputs, Tsid(9))
        return SummaryRun(
            inputs, graph, clustering, splittable, screen_summary(summary_inputs, summary)
        )

    return await once.run(path.stem, run)


async def test_스키마가_받아들여지고_선별을_지납니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    policy: MeetingAnalysisPolicy,
    summary_once: Once[str, SummaryRun],
) -> None:
    run = await _summarized(path, meeting_generator, policy, summary_once)
    assert len(run.result.paragraphs) == len(run.result.clustering.clusters)


async def test_상한을_넘는_묶음은_나뉩니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    policy: MeetingAnalysisPolicy,
    summary_once: Once[str, SummaryRun],
) -> None:
    run = await _summarized(path, meeting_generator, policy, summary_once)
    if not run.splittable:
        pytest.skip("상한을 넘는 묶음이 없는 회의입니다")
    assert len(run.result.clustering.clusters) > len(run.clustering.clusters), run.splittable


async def test_헤드라인이_있고_구형_overview_와_나란히_기록합니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    policy: MeetingAnalysisPolicy,
    summary_once: Once[str, SummaryRun],
    analyze: Analyze,
    record: dict[str, Any],
) -> None:
    run = await _summarized(path, meeting_generator, policy, summary_once)
    transcript = next(case.transcript for case in TRANSCRIPT_CASES if case.name == path.stem)
    legacy = await analyze(transcript)
    record[path.stem] = {
        **_measures(run),
        "legacy_overview": [item.content for item in legacy.sections.get("overview", ())],
    }
    print(path.stem, {k: v for k, v in _measures(run).items() if not isinstance(v, list)})
    assert run.result.headline is not None


def _measures(run: SummaryRun) -> dict[str, Any]:
    inputs, result = run.inputs, run.result
    members = sum(len(c.members) for c in run.clustering.clusters)
    leftover = run.leftover()
    return {
        "proposals": members,
        "relations": len(run.graph.result.relations),
        "relations_per_proposal": round(len(run.graph.result.relations) / max(1, members), 2),
        "leftover_ratio": 0 if leftover is None else round(len(leftover.members) / members, 2),
        "dropped": [f"{d.kind}: {d.reason}" for d in run.graph.dropped],
        "split": {
            "requested": sorted(run.splittable),
            "before": [len(c.members) for c in run.clustering.clusters],
            "after": [len(c.members) for c in result.clustering.clusters],
        },
        "headline": None if result.headline is None else result.headline.text,
        "lead": [s.text for s in result.lead],
        "paragraphs": [
            {
                "topic": p.topic,
                "sentences": [
                    {"text": s.text, "proposals": [label_of(inputs, r) for r in s.proposals]}
                    for s in p.sentences
                ],
                "open": [label_of(inputs, r) for r in p.open],
            }
            for p in result.paragraphs
        ],
    }
