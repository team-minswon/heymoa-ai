"""분석 그래프의 상태와 그 키.

섹션이 서로를 안 봅니다. 그래서 상태가 얇습니다 — 전사 하나와, 섹션들이 각자 쓰는
칸입니다. **섹션끼리 겹치는 것을 막는 것은 의존이 아니라 지시입니다**(`sections.yml`).

채팅 상태와 합치지 않습니다. 분석은 push고 채팅은 pull이라 들고 있는 전사의 모양도
수명도 다릅니다(`agent-design.md`).
"""

from typing import Annotated, Final, TypedDict

__all__ = ["SECTIONS", "TRANSCRIPT", "AnalysisState", "merge"]

TRANSCRIPT: Final = "transcript"
"""섹션 노드들이 읽는 markdown입니다. 그래프가 만들지 않고 부르는 쪽이 넣습니다."""

SECTIONS: Final = "sections"
"""`섹션 키` → 그 섹션의 결과. 노드마다 자기 칸 하나만 씁니다."""


def merge(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    """**병합이 필요합니다.** 섹션 셋이 동시에 끝나는데 그냥 덮어쓰면 하나만 남습니다.

    키가 노드마다 하나라서 충돌은 없습니다. 뒤에 온 것이 이기는 것으로 둡니다.
    """
    return {**left, **right}


class AnalysisState(TypedDict, total=False):
    transcript: str
    sections: Annotated[dict[str, str], merge]
