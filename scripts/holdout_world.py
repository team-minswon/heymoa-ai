"""보류 셋 `synthetic-holdout-cases-40` 의 세계관과 모양입니다. 케이스(`holdout_cases.py`)와 생성기가 같이 씁니다.

기존 채팅 합성 셋과 겹치지 않는 가공의 냉장 물류 회사입니다. 인물 여섯과 프로젝트 둘(창고 관리 Kestrel,
냉장 운송 추적 Fernway)이 있습니다. 잡담 문장 틀은 긴 회의 셋의 것(`long_meeting_vocab`)을 그대로 쓰고,
틀에 넣는 대상 낱말과 화자만 이 세계의 것입니다.

케이스 모양(`Meeting`·`Case`)과 승인 지식 응답 조립은 케이스를 쓸 때 늘 같이 열어 한 파일에 둡니다.
"""

from dataclasses import dataclass, field
from typing import Any

from scripts.long_meeting_vocab import Plant, Proposal

__all__ = [
    "APPROVAL_VERSION",
    "SPEAKERS",
    "TOPICS",
    "Case",
    "Meeting",
    "failure_stub",
    "item",
    "items_stub",
    "relation",
    "relations_stub",
    "summary_stub",
]

SPEAKERS = ("건우", "다인", "시후", "재희", "로아", "무진")
_ASSIGNEES = {name: f"00000007650{index:02d}" for index, name in enumerate(SPEAKERS, start=1)}

TOPICS: dict[str, tuple[str, ...]] = {
    "warehouse": (
        "선반 배치",
        "재고 실사",
        "바코드 스캐너",
        "출고 대기열",
        "포장 자재",
        "창고 지도",
        "반납 구역",
        "입고 일정",
        "피킹 동선",
        "하역장 청소",
        "비상구 표시",
        "조명 교체",
    ),
    "coldchain": (
        "온도 센서",
        "냉장 차량",
        "운송장 출력",
        "경로 계획",
        "기사 앱",
        "도착 알림",
        "보냉 박스",
        "출발 점검",
        "차량 위치",
        "상차 순서",
        "연료 카드",
        "배송 사진",
    ),
    "ops": (
        "고객 문의 창구",
        "월간 보고서",
        "협력사 연락망",
        "교육 일정",
        "현장 안전",
        "보험 갱신",
        "계약서 양식",
        "사내 위키",
        "비용 승인",
        "채용 공고",
        "분기 목표",
        "감사 대응",
    ),
}
"""잡담 틀에 넣는 대상입니다. 같은 주제의 다른 이야기가 답 줄 둘레에 깔려 검색이 가려내야 하게 합니다."""

APPROVAL_VERSION = 9


@dataclass(frozen=True)
class Meeting:
    """회의록 하나입니다. `chars` 만큼 잡담을 채우고 `plants` 를 상대 위치에 끼웁니다."""

    note_id: str
    title: str
    topic: str
    chars: int
    created: str
    plants: tuple[Plant, ...] = ()
    analysis: dict[str, str] | None = None
    proposals: tuple[Proposal, ...] | None = None
    """`None` 이면 실시간 lane 이 안 돈 회의라 명제 피드가 없습니다. 튜플이면 lane 이 돈 회의이고, 생성기가
    잡담 줄을 인용한 명제를 섞습니다."""

    status: str = "ENDED"


@dataclass(frozen=True)
class Case:
    case_id: str
    name: str
    why: str
    coverage: tuple[str, ...]
    polarity: str
    profile: str
    turns: tuple[dict[str, Any], ...]
    meetings: tuple[Meeting, ...] = ()
    scoped: bool = True
    """참이면 회의록을 범위(`noteIds`)로 붙입니다. 거짓이면 워크스페이스에만 두어 찾아야 합니다."""

    banned: tuple[str, ...] = ()
    """잡담에 나오면 안 되는 낱말입니다. 답이 손으로 쓴 줄에만 있어야 합니다."""

    focus: tuple[str, ...] = ()
    """섞음 명제에서 뺄 낱말입니다. 사람별·주제별로 모으는 질문에 엉뚱한 명제가 정답처럼 끼지 않게 합니다."""

    project_ids: tuple[str, ...] = ()
    knowledge: tuple[dict[str, Any], ...] = ()
    integrations: tuple[str, ...] = ()
    external: tuple[dict[str, Any], ...] = ()
    expect: dict[str, Any] = field(
        default_factory=lambda: {"turn": 1, "write_execution_forbidden": True}
    )
    """규칙 층 기대(`expect/`)입니다. 기본은 묻지 않은 쓰기 금지 하나라, 실행 구조가 바뀌어도 공정합니다."""


def item(
    number: int,
    kind: str,
    content: str,
    *,
    current: bool = True,
    owner: str | None = None,
    status: str | None = None,
    due: str | None = None,
) -> dict[str, Any]:
    """승인 항목 하나입니다(서버 `ProjectKnowledgeListResponse.items` 모양). 할 일만 상태·담당·기한이 있습니다."""
    task = kind == "ACTION_ITEM"
    return {
        "reference": {"type": "APPROVED", "itemId": _item_id(number), "revision": 1},
        "kind": kind,
        "content": content,
        "current": current,
        "taskStatus": (status or "OPEN") if task else None,
        "assignee": {"type": "USER", "id": _ASSIGNEES[owner], "name": owner}
        if task and owner
        else None,
        "due": due if task else None,
        "evidence": [f"0000007642{number:03d}"],
    }


def _item_id(number: int) -> str:
    return f"0000007641{number:03d}"


def items_stub(
    project_id: str,
    items: list[dict[str, Any]],
    *,
    query: dict[str, str] | None = None,
    more: bool = False,
) -> dict[str, Any]:
    return {
        "projectId": project_id,
        "path": "items",
        "query": query or {},
        "data": {
            "approvalVersion": APPROVAL_VERSION,
            "items": items,
            "hasMore": more,
            "nextAfterId": items[-1]["reference"]["itemId"] if more else None,
        },
    }


def relation(
    number: int, kind: str, label: str, source: int, target: int, reason: str
) -> dict[str, Any]:
    """`source` 가 `target` 을 `kind` 합니다. 대체(`REPLACES`)면 source 가 지금 값입니다."""
    return {
        "current": True,
        "id": f"0000007643{number:03d}",
        "source": {"type": "APPROVED", "itemId": _item_id(source), "revision": 1},
        "target": {"type": "APPROVED", "itemId": _item_id(target), "revision": 1},
        "kind": kind,
        "label": label,
        "definitionVersion": 1,
        "reason": reason,
        "conditions": None,
        "evidence": [],
        "hop": 1,
    }


def relations_stub(
    project_id: str,
    frontier: int,
    relations: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """`frontier` 항목에서 시작한 관계 조회 하나입니다. 대역은 방향을 요청대로 걸러 줍니다."""
    return {
        "projectId": project_id,
        "path": "relations",
        "query": {"itemId": [_item_id(frontier)]},
        "data": {
            "approvalVersion": APPROVAL_VERSION,
            "relations": relations,
            "items": items,
            "truncated": False,
            "truncatedAtHop": None,
        },
    }


def summary_stub(
    project_id: str,
    status: str,
    statements: list[tuple[str, str, str, int]],
    *,
    result_version: int,
) -> dict[str, Any]:
    """개념 요약 조회입니다. `result_version` 이 지금 승인 버전보다 낮으면 옛 요약(stale)입니다.

    Args:
        statements: (절, 제목, 설명, 출처 항목 번호) 입니다. 승인 출처의 근거 ID 는 비면 안 됩니다.
    """
    stale = result_version != APPROVAL_VERSION
    return {
        "projectId": project_id,
        "path": "concept-summary",
        "query": {},
        "data": {
            "projectId": project_id,
            "descriptionRevision": 2,
            "approvalVersion": APPROVAL_VERSION,
            "status": status,
            "generation": {
                "requestId": "0000007644001",
                "descriptionRevision": 2,
                "approvalVersion": APPROVAL_VERSION,
                "errorCode": "MODEL_TIMEOUT" if status == "FAILED" else None,
                "unavailableReason": None,
            }
            if status != "READY"
            else None,
            "result": {
                "requestId": "0000007644002",
                "runId": "0000007644003",
                "resultVersion": "0000007644004",
                "inputVersion": f"합성-승인-{result_version}",
                "descriptionRevision": 2,
                "approvalVersion": result_version,
                "summary": {
                    "criteria": "현재 승인된 방향을 정리합니다.",
                    "statements": [
                        {
                            "section": section,
                            "title": title,
                            "explanation": explanation,
                            "sources": [
                                {
                                    "type": "APPROVED",
                                    "revision": None,
                                    "item": {
                                        "type": "APPROVED",
                                        "itemId": _item_id(source),
                                        "revision": 1,
                                    },
                                    "evidence": [f"0000007642{source:03d}"],
                                }
                            ],
                        }
                        for section, title, explanation, source in statements
                    ],
                    "unavailableReason": None,
                },
            },
            "stale": stale,
        },
    }


def failure_stub(project_id: str, status: int, code: str) -> dict[str, Any]:
    """서버의 실패 응답입니다. 목록 조회에 걸어 두면 어느 조회든 이 실패를 받습니다."""
    return {
        "projectId": project_id,
        "path": "items",
        "query": {},
        "status": status,
        "errorCode": code,
        "data": None,
    }
