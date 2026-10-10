"""heymoa 쓰기 도구가 모델에게 받는 인자입니다. 경로에 들어가는 id 는 모양을 검사해 다른 경로로 새지 않게 합니다.

바뀌기 전 값(`before`)은 인자로 받지 않습니다. 카드를 내기 전에 코드가 server 에서 읽습니다.
"""

from typing import Annotated, Any, Literal

from langchain_core.tools import InjectedToolArg
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AgendaArgs",
    "AgendaCreateArgs",
    "AgendaDeleteArgs",
    "Assignee",
    "GuestCreateArgs",
    "GuestsArgs",
    "MailArgs",
    "NoteCreateArgs",
    "NoteTitleArgs",
    "NotificationArgs",
    "ParticipantsArgs",
    "ReviewItemArgs",
    "ReviewItemChanges",
    "ReviewItemCreateArgs",
    "ReviewItemsArgs",
    "SegmentSpeakerArgs",
    "SpeakerArgs",
    "SpeakersArgs",
    "TaskArgs",
    "TaskChanges",
    "PersonAssignee",
    "TaskCreateArgs",
    "TaskCreateItem",
    "TasksArgs",
    "TasksCreateArgs",
    "WriteArgs",
]

TSID = r"^[0-9A-HJKMNP-TV-Z]{13}$"
"""server id 의 모양입니다(13자리 TSID). 경로에 실리는 값은 이것만 받습니다."""

LABEL = r"^[A-Z0-9]{1,8}$"
"""정규화된 화자 라벨의 모양입니다(server `AssignSpeakersRequest.label`)."""

Id = Annotated[str, Field(pattern=TSID)]
Date = Annotated[str, Field(description="날짜. 예: 2026-10-17")]


class WriteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtime: Annotated[Any, InjectedToolArg] = None


class Assignee(BaseModel):
    """담당입니다. 사람이면 `type`·`id`, 회의 화자 라벨이면 `type`·`label`(·`note_id`)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["USER", "GUEST", "SPEAKER_LABEL"]
    id: str | None = Field(default=None, description="USER 의 userId 또는 GUEST 의 guestId")
    label: str | None = Field(default=None, description="SPEAKER_LABEL 의 화자 라벨. 예: A")
    note_id: str | None = Field(default=None, description="화자 라벨이 속한 회의 id(할 일만)")


class PersonAssignee(BaseModel):
    """만드는 할 일의 담당입니다. server 는 할 일을 만들 때 사람(USER·GUEST)만 받습니다 — 화자 라벨은 안 됩니다."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["USER", "GUEST"]
    id: str = Field(description="USER 의 userId 또는 GUEST 의 guestId")


class NoteCreateArgs(WriteArgs):
    project_id: Id
    title: str = Field(min_length=1, max_length=200)


class NoteTitleArgs(WriteArgs):
    note_id: Id
    title: str = Field(min_length=1, max_length=200, description="바꿀 제목")


class AgendaCreateArgs(WriteArgs):
    note_id: Id
    content: str = Field(min_length=1, max_length=1000)


class AgendaArgs(WriteArgs):
    note_id: Id
    agenda_id: Id
    content: str = Field(min_length=1, max_length=1000, description="바꿀 안건 내용")


class AgendaDeleteArgs(WriteArgs):
    note_id: Id
    agenda_id: Id


class ParticipantsArgs(WriteArgs):
    note_id: Id
    user_ids: list[Id] = Field(
        description="바꾼 뒤의 참석 멤버 전부(userId). 빠진 멤버는 참석에서 빠집니다"
    )


class GuestCreateArgs(WriteArgs):
    note_id: Id
    display_name: str = Field(min_length=1, max_length=100)


class GuestsArgs(WriteArgs):
    note_id: Id
    guest_ids: list[Id] = Field(description="바꾼 뒤의 손님 참석자 전부(guestId)")


class ReviewItemCreateArgs(WriteArgs):
    note_id: Id
    kind: Literal[
        "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
    ]
    content: str = Field(min_length=1)
    due: Date | None = None
    assignee: Assignee | None = None


class ReviewItemChanges(BaseModel):
    """바꿀 칸만 채웁니다. 기한·담당을 지우려면 `clear_due`·`clear_assignee` 를 켭니다."""

    model_config = ConfigDict(extra="forbid")

    content: str | None = None
    due: Date | None = None
    clear_due: bool = False
    assignee: Assignee | None = None
    clear_assignee: bool = False
    included: bool | None = Field(default=None, description="검토본에 넣을지(false 면 뺍니다)")


class ReviewItemArgs(WriteArgs, ReviewItemChanges):
    note_id: Id
    item_id: Id


class ReviewItemsItem(ReviewItemChanges):
    item_id: Id


class ReviewItemsArgs(WriteArgs):
    note_id: Id
    items: list[ReviewItemsItem] = Field(min_length=1)


class TaskCreateArgs(WriteArgs):
    project_id: Id
    content: str = Field(min_length=1)
    due: Date | None = None
    assignee: PersonAssignee | None = None


class TaskCreateItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    content: str = Field(min_length=1)
    due: Date | None = None
    assignee: PersonAssignee | None = None


class TasksCreateArgs(WriteArgs):
    items: list[TaskCreateItem] = Field(min_length=1)


class TaskChanges(BaseModel):
    """바꿀 칸만 채웁니다. 기한·담당을 지우려면 `clear_due`·`clear_assignee` 를 켭니다."""

    model_config = ConfigDict(extra="forbid")

    content: str | None = None
    due: Date | None = None
    clear_due: bool = False
    assignee: Assignee | None = None
    clear_assignee: bool = False
    task_status: Literal["OPEN", "COMPLETED", "CANCELLED"] | None = None


class TaskArgs(WriteArgs, TaskChanges):
    project_id: Id
    task_id: Id


class TasksItem(TaskChanges):
    project_id: Id
    task_id: Id


class TasksArgs(WriteArgs):
    items: list[TasksItem] = Field(min_length=1)


class SpeakerTarget(BaseModel):
    """누구로 지정하나. 셋 중 하나만 채웁니다. 셋 다 비우면 「참석자 중에 없다」로 확정합니다."""

    model_config = ConfigDict(extra="forbid")

    user_id: Id | None = None
    guest_id: Id | None = None
    participant_id: Id | None = None


class SpeakerAssignment(SpeakerTarget):
    label: str = Field(pattern=LABEL)


class SpeakersArgs(WriteArgs):
    note_id: Id
    assignments: list[SpeakerAssignment] = Field(min_length=1)


class SpeakerArgs(WriteArgs, SpeakerTarget):
    note_id: Id
    label: str = Field(pattern=LABEL)


class SegmentSpeakerArgs(WriteArgs, SpeakerTarget):
    note_id: Id
    segment_id: Id


class NotificationArgs(WriteArgs):
    notification_id: Id


class MailArgs(WriteArgs):
    note_id: Id
    audience: Literal["NOTE_PARTICIPANTS", "USERS"] = Field(
        description="NOTE_PARTICIPANTS 는 회의 참석 멤버 전원, USERS 는 user_ids 의 멤버"
    )
    user_ids: list[Id] = Field(
        default_factory=list, description="audience 가 USERS 일 때 받는 멤버"
    )
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000, description="메일 본문 전문")
