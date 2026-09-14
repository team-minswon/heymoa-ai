"""프로젝트 두 자리의 `expect/` 한 장을 읽는 모양입니다.

키의 뜻은 관계 기대면 파일마다 실린 `expectKeys`, 요약 기대면 데이터셋 카드 설명이 정본입니다. **모르는 키와
모르는 열거 값은 읽을 때 거절합니다** — 채점 중 `KeyError` 로 드러나면 그 케이스의 판정이 통째로 사라집니다.
명제·항목·발화는 TSID 문자열 그대로 둡니다. 규칙 층이 기록 줄의 문자열과 전체 문자열로 비교합니다.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.dto.project_analysis.summary import SummarySection
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "AssigneeExpectation",
    "ChangeExpectation",
    "FieldsExpectation",
    "PairExpectation",
    "ProjectRelationExpectation",
    "ProjectSummaryExpectation",
]

_STRICT = ConfigDict(frozen=True, extra="forbid")

type _Pair = tuple[str, str]
type _Groups = tuple[tuple[str, ...], ...]
"""안쪽은 대체 표기이고 그중 하나가 있으면 됩니다."""


# expect 한 장의 키 구조는 expectKeys·데이터셋 카드가 바뀔 때 같이 바뀌어 한 파일에 둡니다.
class PairExpectation(BaseModel):
    """회의 명제 source → 승인 항목 target 방향의 기대 관계입니다."""

    model_config = _STRICT

    source: str
    target: str
    kinds: tuple[ProjectRelationKind, ...]
    required: bool
    judgments: tuple[RelationJudgment, ...]
    citations_any: tuple[str, ...]

    @property
    def pair(self) -> _Pair:
        return self.source, self.target


class _RelationsExpectation(BaseModel):
    model_config = _STRICT

    pairs: tuple[PairExpectation, ...]
    forbid: tuple[_Pair, ...]
    """방향·종류와 무관하게 두 끝 사이의 모든 관계를 금지합니다."""
    exact_pairs: bool


class AssigneeExpectation(BaseModel):
    """이 회의 화자 담당입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    type: Literal["SPEAKER_LABEL"]
    note_id: str = Field(alias="noteId")
    label: str


class FieldsExpectation(BaseModel):
    """바꾸자는 필드입니다. 적힌 null 은 해제이고, 적지 않은 필드는 그대로 둡니다."""

    model_config = _STRICT

    status: TaskStatus | None = None
    assignee: AssigneeExpectation | None = None
    due: str | None = None
    """`YYYY-MM-DD` 입니다. 기록 줄의 값과 문자열로 비교합니다."""

    @property
    def written_fields(self) -> tuple[str, ...]:
        """파일에 적힌 필드 이름입니다. 선언 순서입니다."""
        return tuple(name for name in type(self).model_fields if name in self.model_fields_set)


class ChangeExpectation(BaseModel):
    model_config = _STRICT

    source: str
    target: str
    fields: FieldsExpectation
    citations_any: tuple[str, ...] = ()

    @property
    def pair(self) -> _Pair:
        return self.source, self.target


class _TaskChangesExpectation(BaseModel):
    model_config = _STRICT

    changes: tuple[ChangeExpectation, ...]
    exact_changes: bool


class ProjectRelationExpectation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    why: str
    expect_keys: dict[str, str] = Field(alias="expectKeys")
    relations: _RelationsExpectation
    task_changes: _TaskChangesExpectation


class ProjectSummaryExpectation(BaseModel):
    """키 이름이 곧 규칙 이름입니다. `unavailable_reason_must_mention` 만 `unavailable_reason` 규칙이 읽습니다.

    기본값이 있는 키는 적지 않으면 그 규칙이 미적용입니다. `forbid`·`task_status` 는 의미로 판정할 기대라
    규칙 층은 모양만 확인합니다.
    """

    model_config = _STRICT

    unavailable: bool
    must_cover: dict[SummarySection, tuple[str, ...]]
    must_not_source: tuple[str, ...]
    must_not_mention: tuple[str, ...]
    must_not_cover: dict[SummarySection, tuple[str, ...]] = Field(default_factory=dict)
    must_mention: dict[SummarySection, _Groups] = Field(default_factory=dict)
    unavailable_reason_must_mention: _Groups = ()
    statement_count: int | None = None
    evidence_subset_of_input: bool = False
    evidence_subset_of_source_item: bool = False
    source_revision_matches_input: bool = False
    description_source_revision: int | None = None
    expected_error: str | None = None
    summary_absent: bool = False
    minimum_input_items: int | None = None
    task_status: dict[str, TaskStatus] = Field(default_factory=dict)
    forbid: tuple[str, ...] = ()
