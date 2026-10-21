"""후보 번호를 관계 종류·방향으로 되돌리고 미판정 칸만 분리합니다."""

import json
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, create_model

from heymoa.application.dto.relations import RelateAnswerDto, RelateRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo

__all__ = ["RelateChecks", "project_checks", "relate_output", "render_relate_request"]


class _Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    number: str
    target_assertion: str
    target_role: str
    test: str
    basis: str
    verdict: Literal["VALID", "INVALID", "INSUFFICIENT"]


class RelateChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checks: list[_Check]


def relate_output(fields: list[str], numbers: list[str]) -> type[RelateChecks]:
    check = create_model(
        "RelateCheck",
        __base__=_Check,
        field=(Literal.__getitem__(tuple(fields)), ...),
        number=(Literal.__getitem__(tuple(numbers)), ...),
    )
    return create_model("RelateChecks", __base__=RelateChecks, checks=(list[check], ...))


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
    return json.dumps({"props": props, "questions": questions}, ensure_ascii=False)


def project_checks(request: RelateRequestDto, output: RelateChecks) -> RelateAnswerDto | None:
    """동일 판정은 합치고 누락·충돌·빈 근거는 미판정으로 남깁니다."""
    cells: dict[tuple[str, str], list[_Check]] = defaultdict(list)
    for check in output.checks:
        cells[(check.field, check.number)].append(check)
    edges: list[RelationEdgeVo] = []
    unavailable: set[Tsid] = set()
    missing = 0
    for number, candidate in enumerate(request.candidates, start=1):
        records = cells[(candidate.rule.field, str(number))]
        verdicts = {r.verdict for r in records}
        grounded = all(
            r.target_assertion.strip()
            and r.target_role.strip()
            and r.test.strip()
            and r.basis.strip()
            for r in records
        )
        if len(verdicts) != 1 or not grounded:
            missing += 1
            unavailable.add(candidate.anchor)
            unavailable.update(
                p for p in request.new if str(p) in (candidate.edge.source, candidate.edge.target)
            )
        elif verdicts == {"VALID"}:
            edges.append(candidate.edge)
    if missing == len(request.candidates):
        return None
    return RelateAnswerDto(tuple(edges), frozenset(unavailable))
