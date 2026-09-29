"""재생 흔적에서 관계 후보 간선을 읽고, 문턱·채택 수로 채택 간선을 다시 고릅니다.

흔적은 재생의 흔적 감싸기가 줄마다 `g8trace.asked` 에 남긴 판정 요청입니다. 요청 하나가 출발 명제
하나이고, 관계 질문마다 후보와 판정자 점수가 같은 순서로 들어 있습니다. 채택은 제품의
`JevRelationJudge` 와 같은 규칙입니다 — 질문마다 문턱 이상인 후보를 점수 높은 순으로 채택 수만큼.
겹침 정책(PREFER·REVIEW)은 다시 적용하지 않습니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["Edge", "Endpoint", "adopt", "read_candidates"]


# 끝점은 간선의 한 칸으로만 쓰여 간선과 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class Endpoint:
    """간선의 한쪽 명제입니다."""

    id: str
    kind: str
    content: str


@dataclass(frozen=True, slots=True)
class Edge:
    """출발 명제가 도착 명제에 대해 그 관계라는 주장 하나입니다."""

    note_id: str
    relation: str
    source: Endpoint
    target: Endpoint
    utterance: str
    """출발 명제의 근거 발화입니다."""

    score: float
    question: int
    """같은 출발·관계 질문의 후보끼리 같은 값입니다. 채택 수를 질문마다 세는 데 씁니다."""

    @property
    def key(self) -> str:
        return f"{self.note_id}:{self.source.id}:{self.relation}:{self.target.id}"


def read_candidates(row: Mapping[str, Any]) -> tuple[Edge, ...]:
    """흔적 한 줄의 관계 후보 전부입니다. 점수가 없는 요청(판정 실패·옛 흔적)은 읽지 않습니다."""
    trace = row.get("g8trace")
    if not trace:
        return ()
    kinds = {key: value["kind"] for key, value in trace["evidence"].items()}
    edges: list[Edge] = []
    asked_rows = [asked for asked in trace["asked"] if "scores" in asked]
    questions = [(asked, question) for asked in asked_rows for question in asked["questions"]]
    for number, (asked, question) in enumerate(questions):
        source = Endpoint(asked["source_id"], asked["kind"], asked["source_content"])
        relation = question["relation"]
        for candidate, score in zip(question["candidates"], asked["scores"][relation], strict=True):
            target = Endpoint(candidate, kinds[candidate], asked["contents"][candidate])
            edges.append(
                Edge(trace["note_id"], relation, source, target, asked["utterance"], score, number)
            )
    return tuple(edges)


def adopt(
    candidates: Iterable[Edge], threshold: float, limits: Mapping[str, int]
) -> tuple[Edge, ...]:
    """질문마다 문턱 이상 후보를 점수 높은 순으로 `limits[관계]` 개까지 채택합니다.

    점수가 같으면 뒤 후보가 앞섭니다. 제품 판정자가 (점수, 번호) 내림차순으로 자릅니다.
    """
    by_question: dict[tuple[str, int], list[Edge]] = {}
    for edge in candidates:
        if edge.score >= threshold:
            by_question.setdefault((edge.note_id, edge.question), []).append(edge)
    return tuple(
        edge
        for group in by_question.values()
        for _, edge in sorted(enumerate(group), key=lambda p: (p[1].score, p[0]), reverse=True)[
            : limits[group[0].relation]
        ]
    )
