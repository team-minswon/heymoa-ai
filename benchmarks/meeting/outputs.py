"""기록 줄 하나(`MeetingAdapter` 가 쓰는 JSON)의 영역 산출을 규칙 층이 보는 모양으로 읽습니다.

**파싱 규약은 여기 한 곳입니다.** 명제·발화 id 는 TSID 문자열 그대로 비교하고, 명제 참조는 id 와 revision
둘입니다. 돌리지 않은 영역은 `ran` 에 없고, 실패한 영역은 `failures` 에 실패 코드가 있으며 산출은 비어 있습니다.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from benchmarks.experiment.recording import Row
from benchmarks.meeting.vocabulary import read_kind
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, EvaluationAxis
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment

__all__ = [
    "ProducedObservation",
    "ProducedReference",
    "ProducedRelation",
    "RegionOutputs",
    "region_result",
    "replace_region_result",
]


def region_result(row: Row, region: AnalysisRegion) -> dict[str, Any] | None:
    """영역 하나의 성공 산출입니다. 돌리지 않았거나 실패한 영역은 해당 없음입니다."""
    found: dict[str, Any] | None = row.get("regions", {}).get(region.value, {}).get("result")
    return found


def replace_region_result(
    row: Row, region: AnalysisRegion, update: Callable[[dict[str, Any]], dict[str, Any]]
) -> Row:
    """영역 하나의 성공 산출을 고친 줄입니다. 돌리지 않았거나 실패한 영역이면 줄 그대로입니다."""
    result = region_result(row, region)
    if result is None:
        return row
    regions = row["regions"]
    value = regions[region.value] | {"result": update(result)}
    return row | {"regions": regions | {region.value: value}}


# 기록 줄의 영역 산출 모양이 바뀔 때 같이 바뀌어 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class ProducedReference:
    id: str
    revision: int


@dataclass(frozen=True, slots=True)
class ProducedRelation:
    source: ProducedReference
    target: ProducedReference
    kind: MeetingRelationKind
    judgment: RelationJudgment
    citations: tuple[str, ...]
    definition_version: int

    def joins(self, first: str, second: str) -> bool:
        """방향과 무관하게 두 명제를 잇나입니다."""
        return {self.source.id, self.target.id} == {first, second}


@dataclass(frozen=True, slots=True)
class _ProducedContext:
    proposals: tuple[ProducedReference, ...]
    citations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProducedObservation:
    axis: EvaluationAxis
    proposals: tuple[ProducedReference, ...]
    citations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ProducedCluster:
    ordinal: int
    nodes: frozenset[str]
    """구성원과 뿌리 안건입니다. 큰 묶음을 나누면 같은 안건이 여러 묶음의 뿌리가 되어 여러 묶음에 있습니다."""


@dataclass(frozen=True, slots=True)
class _ProducedParagraph:
    ordinal: int
    sentences: tuple[tuple[ProducedReference, ...], ...]
    """문장마다 참조한 명제입니다."""
    open: tuple[ProducedReference, ...]


@dataclass(frozen=True, slots=True)
class RegionOutputs:
    ran: frozenset[AnalysisRegion] = frozenset()
    failures: dict[AnalysisRegion, str] = field(default_factory=dict)
    relations: tuple[ProducedRelation, ...] = ()
    contexts: tuple[_ProducedContext, ...] = ()
    observations: tuple[ProducedObservation, ...] = ()
    clusters: tuple[_ProducedCluster, ...] = ()
    paragraphs: tuple[_ProducedParagraph, ...] = ()

    @property
    def summary_references(self) -> frozenset[str]:
        """요약 문장이나 미결 목록이 참조한 명제입니다. 헤드라인·리드는 묶음 순번만 가리켜 빠집니다."""
        return frozenset(
            reference.id
            for paragraph in self.paragraphs
            for references in (*paragraph.sentences, paragraph.open)
            for reference in references
        )

    @classmethod
    def from_row(cls, row: Row) -> "RegionOutputs":
        regions: dict[str, Any] = row.get("regions", {})
        relations = region_result(row, AnalysisRegion.RELATIONS) or {}
        summary = region_result(row, AnalysisRegion.SUMMARY) or {}
        evaluation = region_result(row, AnalysisRegion.EVALUATION) or {}
        return cls(
            ran=frozenset(AnalysisRegion(name) for name in regions),
            failures={
                AnalysisRegion(name): value["failure"]["code"]
                for name, value in regions.items()
                if "failure" in value
            },
            relations=tuple(_to_relation(item) for item in relations.get("relations", ())),
            contexts=tuple(
                _ProducedContext((_to_reference(item["proposal"]),), tuple(item["citations"]))
                for item in relations.get("contexts", ())
            ),
            observations=tuple(
                _to_observation(item) for item in evaluation.get("observations", ())
            ),
            clusters=tuple(
                _to_cluster(item) for item in summary.get("clustering", {}).get("clusters", ())
            ),
            paragraphs=tuple(_to_paragraph(item) for item in summary.get("paragraphs", ())),
        )


def _to_reference(value: dict[str, Any]) -> ProducedReference:
    return ProducedReference(str(value["id"]), int(value["revision"]))


def _to_relation(value: dict[str, Any]) -> ProducedRelation:
    """옛 이름 기록은 지금 종류로 바꿔 읽고, 방향이 뒤집힌 종류는 끝점도 뒤집습니다."""
    kind, flipped = read_kind(value["kind"])
    source, target = _to_reference(value["source"]), _to_reference(value["target"])
    if flipped:
        source, target = target, source
    return ProducedRelation(
        source,
        target,
        kind,
        RelationJudgment(value["judgment"]),
        tuple(value["citations"]),
        int(value["definition_version"]),
    )


def _to_observation(value: dict[str, Any]) -> ProducedObservation:
    return ProducedObservation(
        EvaluationAxis(value["axis"]),
        tuple(_to_reference(item) for item in value["proposals"]),
        tuple(value["citations"]),
    )


def _to_cluster(value: dict[str, Any]) -> _ProducedCluster:
    members = {str(member["proposal"]["id"]) for member in value["members"]}
    agenda = value.get("agenda")
    return _ProducedCluster(
        int(value["ordinal"]), frozenset(members | ({str(agenda["id"])} if agenda else set()))
    )


def _to_paragraph(value: dict[str, Any]) -> _ProducedParagraph:
    return _ProducedParagraph(
        int(value["ordinal"]),
        tuple(
            tuple(_to_reference(item) for item in sentence["proposals"])
            for sentence in value["sentences"]
        ),
        tuple(_to_reference(item) for item in value.get("open", ())),
    )
