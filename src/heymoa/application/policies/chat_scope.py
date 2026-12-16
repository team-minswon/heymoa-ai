"""활성 범위와 노트 상태로 profile 을 고르는 조건입니다."""

from itertools import product
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from heymoa.domain.entities.chat import ChatTurn

__all__ = ["MEETING_STATUSES", "REVIEWABLE_STATUS", "SCOPES", "ProfileMatch", "Scope", "scope_of"]

MEETING_STATUSES = frozenset({"IN_PROGRESS", "PAUSED"})
"""회의 중으로 보는 server `meetingStatus` 값입니다."""

REVIEWABLE_STATUS = "REVIEWABLE"
"""검토 가능으로 보는 server 분석 흐름 상태입니다."""


class Scope(NamedTuple):
    notes: bool
    projects: bool
    meeting: bool
    reviewable: bool


SCOPES: tuple[Scope, ...] = tuple(
    Scope(*axes) for axes in product((True, False), repeat=4) if axes[0] or not (axes[2] or axes[3])
)
"""고를 수 있는 범위 전부입니다. 노트 없이 회의 중이거나 검토 가능인 조합은 뺍니다."""


def scope_of(turn: ChatTurn) -> Scope:
    """턴에서 profile 을 고를 네 축을 뽑습니다."""
    return Scope(
        notes=bool(turn.note_ids),
        projects=bool(turn.project_ids),
        meeting=any(each.meeting_status in MEETING_STATUSES for each in turn.note_states),
        reviewable=any(each.analysis_flow_status == REVIEWABLE_STATUS for each in turn.note_states),
    )


class ProfileMatch(BaseModel):
    """profile 을 고르는 조건입니다. 비운 칸은 상관없음이고, `True` 는 참이어야, `False` 는 거짓이어야 맞습니다."""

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
