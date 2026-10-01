"""활성 범위로 profile 을 고르는 조건입니다.

활성 범위는 사용자가 지금 있는 페이지입니다. 계약이 그것을 따로 싣지 않고 턴의 `noteIds`·`projectIds`
유무로만 보이므로 고르는 축도 그 둘입니다. 회의록 페이지는 `noteIds` 가 있고(프로젝트가 같이 붙을 수
있습니다), 프로젝트 페이지는 `projectIds` 만, 홈은 둘 다 없습니다.
"""

from itertools import product

from pydantic import BaseModel, ConfigDict

__all__ = ["SCOPES", "ProfileMatch", "Scope"]

type Scope = tuple[bool, bool]
"""`(noteIds 가 있나, projectIds 가 있나)` 입니다."""

SCOPES: tuple[Scope, ...] = tuple(product((True, False), (True, False)))
"""고를 수 있는 범위 전부입니다. 기동 검증이 profile 마다 하나라도 고르는지 봅니다."""


class ProfileMatch(BaseModel):
    """비운 칸은 상관없음입니다. `True` 는 있어야, `False` 는 없어야 맞습니다."""

    model_config = ConfigDict(frozen=True)

    notes: bool | None = None
    projects: bool | None = None

    def accepts(self, scope: Scope) -> bool:
        has_notes, has_projects = scope
        return (self.notes is None or self.notes == has_notes) and (
            self.projects is None or self.projects == has_projects
        )

    def is_unconditional(self) -> bool:
        return self.notes is None and self.projects is None
