"""후보 번호를 관계 종류·방향으로 되돌리고 미판정 칸만 분리합니다."""

import json
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, create_model

from heymoa.application.dto.relations import RelateAnswerDto, RelateRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo

__all__ = ["RelateChecks", "project_checks", "relate_output", "render_relate_request"]


class RelateChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid: list[str]
    invalid: list[str]
    insufficient: list[str]


def relate_output(numbers: list[str]) -> type[RelateChecks]:
    number = Literal.__getitem__(tuple(numbers))
    return create_model(
        "RelateChecks",
        __base__=RelateChecks,
        valid=(list.__class_getitem__(number), ...),
        invalid=(list.__class_getitem__(number), ...),
        insufficient=(list.__class_getitem__(number), ...),
    )


def render_relate_request(request: RelateRequestDto) -> str:
    """후보에 등장한 명제와 종류별 출발·도착을 JSON으로 전달합니다."""
    labels = {str(p.id): f"P{n}" for n, p in enumerate(request.proposals, start=1)}
    props = [
        {"id": labels[str(p.id)], "kind": p.kind, "content": p.content, "quote": p.evidence_text}
        for p in request.proposals
    ]
    questions: dict[str, list[dict[str, str]]] = defaultdict(list)
    for number, candidate in enumerate(request.candidates, start=1):
        questions[candidate.rule.field].append(
            {
                "number": str(number),
                "s": labels[candidate.edge.source],
                "t": labels[candidate.edge.target],
            }
        )
    return json.dumps(
        {"props": props, "questions": questions}, ensure_ascii=False, separators=(",", ":")
    )


def project_checks(request: RelateRequestDto, output: RelateChecks) -> RelateAnswerDto | None:
    """동일 판정은 합치고 누락·충돌은 미판정으로 남깁니다."""
    cells: dict[str, set[str]] = defaultdict(set)
    for verdict, numbers in output.model_dump().items():
        for number in numbers:
            cells[number].add(verdict)
    edges: list[RelationEdgeVo] = []
    unavailable: set[Tsid] = set()
    missing = 0
    for number, candidate in enumerate(request.candidates, start=1):
        verdicts = cells[str(number)]
        if len(verdicts) != 1:
            missing += 1
            unavailable.add(candidate.anchor)
            unavailable.update(
                p for p in request.new if str(p) in (candidate.edge.source, candidate.edge.target)
            )
        elif verdicts == {"valid"}:
            edges.append(candidate.edge)
    if missing == len(request.candidates):
        return None
    return RelateAnswerDto(tuple(edges), frozenset(unavailable))
