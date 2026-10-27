"""후보 번호를 관계 종류·방향으로 되돌리고 미판정 칸만 분리합니다."""

import json
from collections import defaultdict
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from heymoa.application.dto.relations import RelateAnswerDto, RelateRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo

__all__ = ["RelateChecks", "project_checks", "render_relate_request"]

_CHECKS = {
    "supports": "s가 t의 실제 목표 필요·선택 이점·사실성 근거를 제공하나요?",
    "challenges": "s가 t 자체의 주장·선택안의 실제 반례·위험인가요?",
    "explains": "s가 t에서 실제 발생한 현상의 원인인가요?",
    "addresses": "s가 t의 실제 질문·문제에 답하거나 대응하나요?",
    "implements": "s의 직접 작업이 t에서 정한 내용의 실제 일부를 수행하나요?",
    "details": "구체적인 s가 포괄적인 t의 같은 범위에 새 값·조건·방법을 더하나요?",
    "updates": "s가 바로 그 t의 현재까지 실제 진행·결과·실패·미착수를 보고하나요?",
}


class RelateCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str
    basis: str
    verdict: Literal["VALID", "INVALID", "INSUFFICIENT"]


class RelateChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checks: list[RelateCheck]

    def has_unknown_numbers(self, request: RelateRequestDto) -> bool:
        """후보에 없는 번호가 섞였는지입니다. 섞인 답은 통째로 버리고 다시 부릅니다."""
        numbers = {str(n) for n in range(1, len(request.candidates) + 1)}
        return any(check.number not in numbers for check in self.checks)


def render_relate_request(
    request: RelateRequestDto, *, labels: Mapping[str, str] | None = None
) -> str:
    """후보마다 출발·도착 명제를 직접 보여 주고 같은 인용문은 참조로 공유합니다."""
    proposal_labels = {str(p.id): f"P{n}" for n, p in enumerate(request.proposals, start=1)}
    quotes = {
        quote: f"Q{n}"
        for n, quote in enumerate(
            dict.fromkeys(p.evidence_text for p in request.proposals), start=1
        )
    }
    props = {
        str(p.id): {
            "id": proposal_labels[str(p.id)],
            "kind": p.kind,
            "content": p.content,
            "quote": quotes[p.evidence_text],
        }
        for p in request.proposals
    }
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for number, candidate in enumerate(request.candidates, start=1):
        field = candidate.rule.field
        grouped[field].append(
            {
                "number": str(number),
                "field": field,
                "s": props[candidate.edge.source],
                "t": props[candidate.edge.target],
                "check": _CHECKS[field] if labels is None else labels[f"code/live/check/{field}"],
            }
        )
    return json.dumps(
        {
            "quotes": {ref: quote for quote, ref in quotes.items()},
            "candidates": [row for rows in grouped.values() for row in rows],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def project_checks(request: RelateRequestDto, output: RelateChecks) -> RelateAnswerDto | None:
    """동일 판정은 합치고 누락·충돌・빈 근거는 미판정으로 남깁니다."""
    cells: dict[str, list[RelateCheck]] = defaultdict(list)
    for check in output.checks:
        cells[check.number].append(check)
    edges: list[RelationEdgeVo] = []
    unavailable: set[Tsid] = set()
    missing = 0
    for number, candidate in enumerate(request.candidates, start=1):
        records = cells[str(number)]
        verdicts = {record.verdict for record in records}
        if len(verdicts) != 1 or any(not record.basis.strip() for record in records):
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
