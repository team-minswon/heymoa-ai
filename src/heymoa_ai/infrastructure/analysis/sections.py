"""분석 항목 하나 = 키 + 지시문. `SECTIONS`에 더하면 그래프가 노드를 만듭니다."""

from dataclasses import dataclass

__all__ = ["SECTIONS", "Section"]


@dataclass(frozen=True, slots=True)
class Section:
    key: str
    instruction: str
    prompt_name: str


OVERVIEW = Section(
    key="overview",
    prompt_name="analysis/overview",
    instruction=(
        "위 회의에서 무엇을 다뤘고 무엇이 정해졌는지 3~5문장으로 요약하라.\n"
        "제목 없이 본문만 markdown으로 쓴다. 전사에 없는 내용을 지어내지 않는다."
    ),
)

ACTION_ITEMS = Section(
    key="action_items",
    prompt_name="analysis/action_items",
    instruction=(
        "위 회의에서 나온 실행 항목을 markdown 목록으로 뽑아라.\n"
        "`- `로 시작하는 한 줄 항목으로 쓴다. 담당자가 분명하면 `- 민수: 배포 스크립트 수정`처럼 앞에 적는다.\n"
        "실제로 누군가 해야 하는 일만 담는다. 논의만 하고 끝난 것은 제외한다.\n"
        "할 일이 없으면 아무것도 쓰지 마라 — 없는 일을 만들지 않는다."
    ),
)

INSIGHTS = Section(
    key="insights",
    prompt_name="analysis/insights",
    instruction=(
        "위 회의에서 나중에 다시 볼 가치가 있는 것을 markdown 목록으로 뽑아라.\n"
        "`- `로 시작하는 한 줄 항목으로 쓴다.\n"
        "드러난 문제, 리스크, 결정을 내린 근거 같은 것이다.\n"
        "실행 항목과 겹치는 내용은 넣지 않는다. 없으면 아무것도 쓰지 마라."
    ),
)

SECTIONS = (OVERVIEW, ACTION_ITEMS, INSIGHTS)
