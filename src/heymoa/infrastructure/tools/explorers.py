"""탐색 agent 에 맡기는 위임 선언입니다. 오케스트레이터에게는 도구로 보이고, 실행은 탐색 agent 갈래가 합니다.

선언의 함수는 불리지 않습니다 — 라우터가 이 이름의 호출을 탐색 agent 갈래로 보냅니다. 위임은 화면의 단계
줄로 서지 않습니다. 에이전트를 부른 사실보다 탐색 agent 가 실제로 부르는 도구가 화면에 섭니다(APP-848).
"""

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["SUFFIX", "contract_name", "label_of", "tool_specs"]

SUFFIX = ".explore"
"""탐색 agent 이름 뒤에 붙는 계약 이름 꼬리입니다. `meetings` → `meetings.explore` → 모델에게는 `meetings_explore`."""


class _Delegation(BaseModel):
    question: str = Field(
        min_length=1,
        description="사용자의 원 질문을 고치지 않고 그대로 옮깁니다.",
    )
    goal: str = Field(
        min_length=1,
        description=(
            "원 질문에서 이 탐색이 답할 항목과 회의·기간·자료 범위만 적습니다. "
            "값만 물었으면 선정 근거·이유·이력을 추가하지 않습니다. 예: 앱 스토어 최종 제출일"
        ),
    )


class _MeetingsDelegation(_Delegation):
    notes: list[str] = Field(
        default_factory=list,
        description='이 회의들 안에서만 찾게 좁힐 회의록 번호입니다. 예: ["N1"]. 좁히지 않으면 비웁니다.',
    )


_SCHEMAS: dict[str, type[_Delegation]] = {"meetings": _MeetingsDelegation}

_DESCRIPTIONS = {
    "meetings": (
        "회의에서 답을 찾는 탐색 agent 에 맡깁니다. 회의 분석(요약·결정·할 일), 회의 중 정리된 명제와 "
        "그 번복 이력, 전사 발언을 찾아 근거 번호(N·D)가 붙은 발견으로 돌려줍니다. 지도만으로 답할 수 "
        "없을 때 부릅니다."
    ),
    "knowledge": (
        "선택 프로젝트의 승인 지식에서 답을 찾는 탐색 agent 에 맡깁니다. 승인된 결정·할 일의 전문과 근거, "
        "항목 사이 관계를 찾아 근거 번호(K·P)가 붙은 발견으로 돌려줍니다. 승인된 할 일의 명시한 과거 판도 "
        "이 탐색에서 같은 승인 항목 ID와 요청 revision으로 읽습니다. 회의 원명제 조회와 구분합니다."
    ),
    "workspace": (
        "heymoa 워크스페이스의 지금 상태를 읽는 탐색 agent 에 맡깁니다. 할 일(담당·기한·상태), 멤버·손님, "
        "프로젝트, 회의 검토본·안건·정리 현황을 읽어 발견으로 돌려줍니다. 여러 자료 대조나 앞 결과에 따른 "
        "추가 탐색이 필요할 때만 맡깁니다. 내 할 일·정리 현황 같은 단순 조회는 직접 읽습니다."
    ),
}

_LABELS = {"meetings": "회의 탐색", "knowledge": "승인 지식 탐색", "workspace": "워크스페이스 탐색"}


def contract_name(explorer: str) -> str:
    return f"{explorer}{SUFFIX}"


def label_of(explorer: str) -> str:
    """단계 줄과 발견 머리에 쓰는 사람 말 이름입니다."""
    return _LABELS.get(explorer, explorer)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return tuple(_spec(name, limits) for name in _DESCRIPTIONS)


def _spec(explorer: str, limits: RenderingLimits) -> ToolSpec:
    name = contract_name(explorer)

    def build(deps: ToolDeps) -> BaseTool:
        def delegate(question: str, goal: str, notes: list[str] | None = None) -> str:
            return goal

        return StructuredTool.from_function(
            func=delegate,
            name=name.replace(".", "_"),
            description=_DESCRIPTIONS[explorer],
            args_schema=_SCHEMAS.get(explorer, _Delegation),
        )

    return ToolSpec(
        name=name,
        bundle=name,
        kind="read",
        credential=None,
        build=build,
        # 발견은 탐색 agent 갈래가 바로 답으로 답니다. 이 상한은 그 길을 지나지 않습니다.
        max_chars=limits.tool_result_chars,
        step_line=False,
    )
