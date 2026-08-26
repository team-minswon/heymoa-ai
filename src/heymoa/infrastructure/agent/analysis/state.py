"""분석 그래프의 상태와 그 키.

섹션이 서로를 안 봐서 상태가 얇습니다. 전사 하나와 섹션들이 각자 쓰는 칸입니다.
채팅 상태와 합치지 않는 이유는 `agent-design.md`에 있습니다.
"""

from typing import Annotated, Final, TypedDict

from heymoa.domain.entities.analysis import MeetingItem

__all__ = ["LEDGER", "SECTIONS", "TRANSCRIPT", "AnalysisState", "Items", "merge"]

TRANSCRIPT: Final = "transcript"
"""섹션 노드들이 읽는 markdown입니다. 그래프가 만들지 않고 부르는 쪽이 넣습니다."""

LEDGER: Final = "ledger"
"""회의 중에 쌓인 후보 원장입니다. **없을 수 있습니다** — 그때는 전사만으로 갑니다."""

SECTIONS: Final = "sections"
"""`섹션 키` → 그 섹션의 항목들. 노드마다 자기 칸 하나만 씁니다."""

type Items = dict[str, tuple[MeetingItem, ...]]


def merge(left: Items, right: Items) -> Items:
    """섹션이 동시에 끝나므로 덮어쓰면 하나만 남습니다. 키가 노드마다 하나라 충돌은 없습니다."""
    return {**left, **right}


class AnalysisState(TypedDict, total=False):
    transcript: str
    ledger: str
    sections: Annotated[Items, merge]
