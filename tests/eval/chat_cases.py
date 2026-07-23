"""챗봇 골든 데이터셋을 읽습니다.

전사·노트는 전부 합성입니다. 실제 회의 녹취를 넣지 마세요 — 개인정보이고 저장소에 남습니다.

기대값은 정답 문장이 아니라 **검증 가능한 명제**로 적습니다. 분석 eval과 같은 규칙입니다 —
LLM은 매번 다른 문장을 주기 때문에 "이 문장이 나와야 한다"는 통과할 수 없습니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent / "chat_data"


@dataclass(frozen=True, slots=True)
class Turn:
    user: str
    must_mention: list[str | list[str]]
    """문자열이면 그대로, 리스트면 그중 하나만 있어도 됩니다 (표기 차이 흡수)."""
    must_not_mention: list[str]
    tools: list[str]
    """이 턴에 불려야 하는 도구의 계약 이름들 (subset)."""
    forbid: list[str]
    """이 턴에 부르면 안 되는 도구들. 메타 질문이 검색을 고르는 잘못을 막습니다."""
    pairs: list[tuple[str, str | list[str]]]
    """[담당자, 작업] 짝. 둘이 답의 한 줄에 같이 있어야 합니다 (뒤바꿈 방지)."""
    signals_unknown: bool
    """답이 "모른다/없다"를 신호해야 하나. 없는 정보를 물었을 때 지어내면 안 됩니다."""


@dataclass(frozen=True, slots=True)
class ChatCase:
    name: str
    why: str
    profile: str
    note: dict[str, Any] | None
    workspace_notes: list[dict[str, Any]]
    search_hits: list[dict[str, Any]]
    turns: tuple[Turn, ...]


def _load(path: Path) -> ChatCase:
    raw = json.loads(path.read_text(encoding="utf-8"))
    turns = tuple(
        Turn(
            user=t["user"],
            must_mention=t["expect"].get("must_mention", []),
            must_not_mention=t["expect"].get("must_not_mention", []),
            tools=t["expect"].get("tools", []),
            forbid=t["expect"].get("forbid", []),
            pairs=[(p[0], p[1]) for p in t["expect"].get("pairs", [])],
            signals_unknown=t["expect"].get("signals_unknown", False),
        )
        for t in raw["turns"]
    )
    return ChatCase(
        name=raw["name"],
        why=raw["why"],
        profile=raw["profile"],
        note=raw.get("note"),
        workspace_notes=raw.get("workspace_notes", []),
        search_hits=raw.get("search_hits", []),
        turns=turns,
    )


CHAT_CASES = tuple(_load(path) for path in sorted(DATA.glob("*.json")))
CHAT_IDS = tuple(path.stem for path in sorted(DATA.glob("*.json")))
