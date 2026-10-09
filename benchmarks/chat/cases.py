"""채팅 케이스를 읽습니다.

전사·노트는 전부 합성입니다. 실제 회의 녹취를 넣지 마세요 — 개인정보이고 저장소에 남습니다.

기대값은 정답 문장이 아니라 **검증 가능한 명제**로 적습니다. 분석 eval과 같은 규칙입니다 —
LLM은 매번 다른 문장을 주기 때문에 "이 문장이 나와야 한다"는 통과할 수 없습니다.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = [
    "EVAL_NOTE_ID",
    "EVAL_USER_ID",
    "EVAL_WORKSPACE_ID",
    "ChatCase",
    "KnowledgeStub",
    "Turn",
    "build_case",
    "load_cases",
]

EVAL_NOTE_ID = "0NOTEA0000001"
"""`note` profile 케이스가 범위에 붙이는 회의록 id 입니다. 실행기와 조회 대역이 같은 값을 봅니다.
기존 케이스 JSON 이 이 값을 싣고 있고 노트 조회는 TSID 로 읽지 않아 그대로 둡니다."""

EVAL_WORKSPACE_ID = "0W0RKSPACE001"
"""케이스 대화의 워크스페이스입니다. 승인 지식 조회가 조회 주체로 읽어 canonical TSID 여야 합니다."""

EVAL_USER_ID = "0MEMBER000001"
"""메시지를 보낸 사용자입니다. 승인 지식 조회의 조회 주체라 canonical TSID 여야 합니다."""


# 턴·대역·케이스는 케이스 JSON 한 벌의 모양이라 같은 이유로 함께 바뀌어 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class Turn:
    user: str
    must_mention: list[str | list[str]]
    """문자열이면 그대로, 리스트면 그중 하나만 있어도 됩니다 (표기 차이 흡수)."""
    must_not_mention: list[str]
    must_not_match: list[str]
    """이 정규식에 걸리면 실패. 숫자 날짜·시각 환각처럼 문자열 목록으로 못 막는 것들."""
    tools: list[str]
    """이 턴에 불려야 하는 도구의 계약 이름들 (subset)."""
    forbid: list[str]
    """이 턴에 부르면 안 되는 도구들. 메타 질문이 검색을 고르는 잘못을 막습니다."""
    pairs: list[tuple[str, str | list[str]]]
    """[담당자, 작업] 짝. 둘이 답의 한 줄에 같이 있어야 합니다 (뒤바꿈 방지)."""
    signals_unknown: bool
    """답이 "모른다/없다"를 신호해야 하나. 없는 정보를 물었을 때 지어내면 안 됩니다."""

    tool_args: dict[str, list[str]]
    """계약 이름 → 그 도구를 부를 때 인자에 담겨야 하는 핵심어들.

    도구를 **골랐는가**와 **무엇으로 불렀는가**는 다른 질문입니다. `query="회의"`처럼
    핵심어 없는 값으로 불러도 도구 이름만 보면 통과합니다.
    """


@dataclass(frozen=True, slots=True)
class Stub:
    """외부 provider 응답 하나입니다. 요청 문자열이 `match`를 전부 담으면 이것을 줍니다."""

    match: tuple[str, ...]
    status: int
    body: Any


@dataclass(frozen=True, slots=True)
class ChatCase:
    name: str
    why: str
    profile: str
    """실은 scope입니다. 이름을 갈면 이미 올라간 Langfuse 아이템이 안 읽힙니다."""

    kind: str
    """**더 이상 안 봅니다.** 공유 챗봇이 사라졌습니다.

    이름을 지우지 않는 것은 이미 올라간 Langfuse 아이템이 이 키로 붙어 있어서입니다.
    """

    integrations: tuple[str, ...]
    """이 케이스가 연동된 것으로 칠 provider들. 하네스가 가짜 토큰을 만들어 넣습니다."""

    external: tuple[Stub, ...]
    """provider API 대역. 여기 없는 요청이 오면 대역이 실패를 냅니다."""

    approves: bool
    """승인 요청이 오면 승인할 것인가. 안 하면 그 턴이 승인 대기로 남습니다."""

    rejects: bool
    """승인 요청이 오면 거절할 것인가. 거절 뒤 쓰기를 다시 청하는지 재는 케이스가 씁니다."""

    reasoning_ceiling: int
    """추론 토큰 상한입니다. 0이면 안 봅니다. 실측한 날짜와 값을 케이스 JSON에 적습니다."""

    note: dict[str, Any] | None
    note_bodies: dict[str, dict[str, Any]]
    """note_id → 노트 컨텍스트. workspace에서 notes.read가 맞는 노트를 받게 합니다."""
    workspace_notes: list[dict[str, Any]]
    search_hits: list[dict[str, Any]]
    """검색 도구 결과에 반드시 담겨야 하는 조각. 검색이 빈 결과였는지(주입 제목으로만 답했는지)를 잡습니다."""
    turns: tuple[Turn, ...]

    note_ids: tuple[str, ...] = ()
    """이 턴의 범위입니다. 안 적으면 `profile`에서 유추합니다(`note`면 기본 회의록 하나).

    **범위는 힌트입니다** — 검색은 워크스페이스 전체를 봅니다. 심은 hit이 hit으로 나오려면
    그 회의록이 `workspace_notes`에 있어야 합니다.
    """

    project_ids: tuple[str, ...] = ()
    """이 턴에 붙인 프로젝트입니다. 승인 지식 도구는 이 범위를 먼저 봅니다."""

    note_state: str | None = None
    """범위 회의에 붙일 노트 상태(`meeting`·`review`)입니다. 케이스 JSON 이 아니라 실험 조건이 정합니다."""

    knowledge: tuple["KnowledgeStub", ...] = field(default_factory=tuple)
    """승인 지식 조회 대역입니다. 맞는 것이 없으면 서버처럼 `NOT_FOUND` 로 답합니다."""

    proposal_changes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    """note_id → 명제 변경 피드의 행(`ProposalChangesResponse.changes` 모양)입니다. 오래된 순으로 적습니다.

    안 적은 회의는 빈 피드입니다 — 실시간 lane 이 안 돈 회의와 같습니다. 인용 sequence 는
    `note_bodies` 전사의 줄 번호(1부터)이고, 전사 구간 조회가 같은 번호로 줄을 자릅니다.
    """

    def scoped_note_ids(self) -> tuple[str, ...]:
        """이 턴의 범위 회의입니다. `note` 케이스가 범위를 안 적으면 기본 회의록 하나입니다."""
        return self.note_ids or ((EVAL_NOTE_ID,) if self.profile == "note" else ())

    def is_meeting_in_progress(self, note_id: str) -> bool:
        """회의 중 조건에서 이 노트가 진행 중인 범위 회의로 보여야 하나입니다."""
        return self.note_state == "meeting" and note_id in self.scoped_note_ids()

    def __post_init__(self) -> None:
        if self.approves and self.rejects:
            raise ValueError(f"{self.name}: 승인과 거절을 같이 적었습니다")

    @property
    def approval_decision(self) -> ApprovalDecision | None:
        """승인 요청에 줄 답입니다. 비면 답하지 않아 그 턴이 승인 대기로 남습니다."""
        if self.approves:
            return ApprovalDecision.APPROVED
        if self.rejects:
            return ApprovalDecision.REJECTED
        return None


@dataclass(frozen=True, slots=True)
class KnowledgeStub:
    """승인 지식 조회 응답 하나입니다.

    **조회 조건까지 맞춰야 답합니다.** 관계 조회는 같은 경로를 frontier 마다 부르므로, 경로만 보면
    여러 홉 탐색이 매번 같은 응답을 받아 홉을 넘어가는지 잴 수 없습니다.
    """

    path: str
    """`/knowledge/` 뒤의 경로입니다. `items` · `items/<항목 id>` · `relations` · `concept-summary`."""

    query: dict[str, str | list[str]]
    """요청 파라미터 중 맞춰야 하는 것만 적습니다. 여러 값(`itemId`)은 목록으로, 순서는 안 봅니다."""

    data: dict[str, Any] | None
    """서버 응답 봉투의 `data` 입니다. 모양은 `infrastructure/server/schemas/` 의 조회 본문이 정합니다.
    실패 응답이면 비웁니다."""

    status: int = 200
    """응답 상태입니다. 200 이 아니면 서버의 실패 응답(권한 없음·충돌·없음)을 흉내 냅니다."""

    error_code: str | None = None
    """실패 응답의 `error.code` 입니다. `infrastructure/server/knowledge_request.py` 가 읽는 값을 씁니다."""

    project_id: str | None = None
    """이 응답을 줄 프로젝트입니다. 비면 어느 프로젝트 조회에도 답합니다. 여러 프로젝트가 서로 다른
    승인 지식을 가질 때 적습니다."""

    attempt: int | None = None
    """같은 조회(프로젝트·경로·조건)의 몇 번째 요청에 답하나입니다(1부터). 비면 매번 답합니다.
    충돌 뒤 다시 읽으면 성공하는 흐름처럼 재조회마다 응답이 달라야 할 때 적습니다."""

    @property
    def specificity(self) -> int:
        """적어 둔 조건(조회 조건·프로젝트·차례)의 수입니다. 한 요청에 여럿이 맞으면 많은 쪽이 답합니다."""
        return len(self.query) + (self.project_id is not None) + (self.attempt is not None)


def load_cases(folder: Path) -> dict[str, ChatCase]:
    """폴더의 케이스를 파일 이름 순으로 읽습니다. 키는 확장자를 뺀 파일 이름입니다."""
    return {
        path.stem: build_case(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*.json"))
    }


def build_case(raw: dict[str, Any]) -> ChatCase:
    """케이스 JSON 한 벌을 읽습니다. 파일에서 읽는 쪽과 Langfuse 아이템에서 읽는 쪽이 같습니다."""
    return ChatCase(
        name=raw["name"],
        why=raw["why"],
        profile=raw["profile"],
        kind=raw.get("kind", "personal"),
        note_ids=tuple(raw.get("noteIds", ())),
        integrations=tuple(raw.get("integrations", [])),
        external=tuple(_to_stub(each) for each in raw.get("external", [])),
        approves=bool(raw.get("approves", False)),
        rejects=bool(raw.get("rejects", False)),
        reasoning_ceiling=int(raw.get("reasoning_ceiling", 0)),
        note=raw.get("note"),
        note_bodies=raw.get("note_bodies", {}),
        workspace_notes=raw.get("workspace_notes", []),
        search_hits=raw.get("search_hits", []),
        turns=tuple(_to_turn(each) for each in raw["turns"]),
        project_ids=tuple(raw.get("projectIds", ())),
        knowledge=tuple(_to_knowledge_stub(each) for each in raw.get("knowledge", [])),
        proposal_changes=raw.get("proposal_changes", {}),
    )


def _to_turn(raw: dict[str, Any]) -> Turn:
    expect = raw["expect"]
    return Turn(
        user=raw["user"],
        must_mention=expect.get("must_mention", []),
        must_not_mention=expect.get("must_not_mention", []),
        must_not_match=expect.get("must_not_match", []),
        tools=expect.get("tools", []),
        forbid=expect.get("forbid", []),
        pairs=[(pair[0], pair[1]) for pair in expect.get("pairs", [])],
        signals_unknown=expect.get("signals_unknown", False),
        tool_args={name: list(words) for name, words in expect.get("tool_args", {}).items()},
    )


def _to_stub(raw: dict[str, Any]) -> Stub:
    return Stub(match=tuple(raw["match"]), status=int(raw.get("status", 200)), body=raw["json"])


def _to_knowledge_stub(raw: dict[str, Any]) -> KnowledgeStub:
    return KnowledgeStub(
        path=str(raw["path"]),
        query=dict(raw.get("query", {})),
        data=raw.get("data"),
        status=int(raw.get("status", 200)),
        error_code=raw.get("errorCode"),
        project_id=raw.get("projectId"),
        attempt=int(raw["attempt"]) if "attempt" in raw else None,
    )
