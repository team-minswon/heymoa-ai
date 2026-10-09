"""활성 범위와 노트 상태로 profile 을 고르는 조건입니다.

활성 범위는 사용자가 지금 있는 페이지입니다. 계약이 그것을 따로 싣지 않고 턴의 `noteIds`·`projectIds`
유무로만 보이므로 범위 축은 그 둘입니다. 회의록 페이지는 `noteIds` 가 있고(프로젝트가 같이 붙을 수
있습니다), 프로젝트 페이지는 `projectIds` 만, 홈은 둘 다 없습니다.

상태 축 둘은 server 가 턴 시작 때 찍은 노트 상태(`noteStates`)에서 뽑습니다. 범위 노트 중 하나라도
회의 중이면 회의 중, 검토 가능이면 검토 가능입니다. 상태가 안 오면 둘 다 거짓이라 범위만으로 고릅니다.
"""

from itertools import product
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from heymoa.domain.entities.chat import ChatTurn

__all__ = ["MEETING_STATUSES", "REVIEWABLE_STATUS", "SCOPES", "ProfileMatch", "Scope", "scope_of"]

MEETING_STATUSES = frozenset({"IN_PROGRESS", "PAUSED"})
"""회의 중으로 보는 server `meetingStatus` 값입니다. 일시정지도 회의가 안 끝난 것입니다."""

REVIEWABLE_STATUS = "REVIEWABLE"
"""검토 가능으로 보는 server 분석 흐름 상태입니다. 회의 진행은 이 값으로 판정하지 않습니다 —
끝나지 않은 회의도 분석 전 단계 값으로 나옵니다."""


# `Scope` 와 `ProfileMatch` 는 축이 늘 때 함께 바뀌어 한 파일에 둡니다.
class Scope(NamedTuple):
    notes: bool
    projects: bool
    meeting: bool
    reviewable: bool


SCOPES: tuple[Scope, ...] = tuple(
    Scope(*axes) for axes in product((True, False), repeat=4) if axes[0] or not (axes[2] or axes[3])
)
"""고를 수 있는 범위 전부입니다. 노트가 없으면 회의 중도 검토 가능도 될 수 없어 그 조합은 뺍니다.
기동 검증이 profile 마다 하나라도 고르는지 봅니다."""


def scope_of(turn: ChatTurn) -> Scope:
    """턴에서 profile 을 고를 네 축을 뽑습니다."""
    return Scope(
        notes=bool(turn.note_ids),
        projects=bool(turn.project_ids),
        meeting=any(each.meeting_status in MEETING_STATUSES for each in turn.note_states),
        reviewable=any(each.analysis_flow_status == REVIEWABLE_STATUS for each in turn.note_states),
    )


class ProfileMatch(BaseModel):
    """비운 칸은 상관없음입니다. `True` 는 참이어야, `False` 는 거짓이어야 맞습니다."""

    model_config = ConfigDict(frozen=True)

    notes: bool | None = None
    projects: bool | None = None
    meeting: bool | None = None
    reviewable: bool | None = None

    def accepts(self, scope: Scope) -> bool:
        return all(
            want is None or want == have
            for want, have in (
                (self.notes, scope.notes),
                (self.projects, scope.projects),
                (self.meeting, scope.meeting),
                (self.reviewable, scope.reviewable),
            )
        )

    def is_unconditional(self) -> bool:
        return all(
            want is None for want in (self.notes, self.projects, self.meeting, self.reviewable)
        )
