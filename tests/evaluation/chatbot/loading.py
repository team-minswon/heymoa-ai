"""챗봇 골든 데이터셋을 읽습니다.

전사·노트는 전부 합성입니다. 실제 회의 녹취를 넣지 마세요 — 개인정보이고 저장소에 남습니다.

기대값은 정답 문장이 아니라 **검증 가능한 명제**로 적습니다. 분석 eval과 같은 규칙입니다 —
LLM은 매번 다른 문장을 주기 때문에 "이 문장이 나와야 한다"는 통과할 수 없습니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CASE_DIR = Path(__file__).parent / "cases"


EVAL_NOTE_ID = "0NOTEA0000001"
"""`note` profile 케이스가 범위에 붙이는 회의록 id 입니다. 하네스와 조회 대역이 같은 값을 봅니다."""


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

    reasoning_ceiling: int
    """추론 토큰 상한입니다. 0이면 안 봅니다. 실측한 날짜와 값을 케이스 JSON에 적습니다."""

    note: dict[str, Any] | None
    note_bodies: dict[str, dict[str, Any]]
    """note_id → 노트 컨텍스트. workspace에서 notes.read가 맞는 노트를 받게 합니다."""
    workspace_notes: list[dict[str, Any]]
    search_hits: list[dict[str, Any]]
    search_returns: str
    """검색 도구 결과에 반드시 담겨야 하는 조각. 검색이 빈 결과였는지(주입 제목으로만 답했는지)를 잡습니다."""
    turns: tuple[Turn, ...]

    note_ids: tuple[str, ...] = ()
    """이 턴의 범위입니다. 안 적으면 `profile`에서 유추합니다(`note`면 기본 회의록 하나).

    **범위는 힌트입니다** — 검색은 워크스페이스 전체를 봅니다. 심은 hit이 hit으로 나오려면
    그 회의록이 `workspace_notes`에 있어야 합니다.
    """


def build_case(raw: dict[str, Any]) -> ChatCase:
    """케이스 JSON 한 벌을 읽습니다. 파일에서 읽는 쪽과 Langfuse 아이템에서 읽는 쪽이 같습니다."""
    turns = tuple(
        Turn(
            user=t["user"],
            must_mention=t["expect"].get("must_mention", []),
            must_not_mention=t["expect"].get("must_not_mention", []),
            must_not_match=t["expect"].get("must_not_match", []),
            tools=t["expect"].get("tools", []),
            forbid=t["expect"].get("forbid", []),
            pairs=[(p[0], p[1]) for p in t["expect"].get("pairs", [])],
            signals_unknown=t["expect"].get("signals_unknown", False),
            tool_args={k: list(v) for k, v in t["expect"].get("tool_args", {}).items()},
        )
        for t in raw["turns"]
    )
    return ChatCase(
        name=raw["name"],
        why=raw["why"],
        profile=raw["profile"],
        kind=raw.get("kind", "personal"),
        note_ids=tuple(raw.get("noteIds", ())),
        integrations=tuple(raw.get("integrations", [])),
        external=tuple(
            Stub(match=tuple(s["match"]), status=int(s.get("status", 200)), body=s["json"])
            for s in raw.get("external", [])
        ),
        approves=bool(raw.get("approves", False)),
        reasoning_ceiling=int(raw.get("reasoning_ceiling", 0)),
        note=raw.get("note"),
        note_bodies=raw.get("note_bodies", {}),
        workspace_notes=raw.get("workspace_notes", []),
        search_hits=raw.get("search_hits", []),
        search_returns=raw.get("search_returns", ""),
        turns=turns,
    )


def _load(path: Path) -> ChatCase:
    return build_case(json.loads(path.read_text(encoding="utf-8")))


CHAT_CASES = tuple(_load(path) for path in sorted(CASE_DIR.glob("*.json")))
CHAT_IDS = tuple(path.stem for path in sorted(CASE_DIR.glob("*.json")))
