"""담당을 가리키는 참조입니다. 모델이 쓴 이름 원문은 담지 않습니다.

회의 결과의 담당과 프로젝트 할 일의 담당은 함께 바뀌어 한 파일에 둡니다.
"""

from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "MeetingAssignee",
    "ParticipantAssignee",
    "PersonAssignee",
    "ProjectAssignee",
    "SpeakerAssignee",
    "SpeakerLabelAssignee",
]


@dataclass(frozen=True, slots=True)
class SpeakerAssignee:
    """회의에서 말한 사람입니다. 요청 `speakers` 의 id 를 그대로 가리킵니다."""

    speaker_id: str

    def __post_init__(self) -> None:
        if not self.speaker_id.strip():
            raise ValueError("화자 담당의 식별자가 비었습니다")


@dataclass(frozen=True, slots=True)
class ParticipantAssignee:
    """회의에서 말하지 않은 참여자입니다. 계정 또는 임시 참여자를 가리킵니다."""

    kind: ParticipantKind
    id: Tsid


type MeetingAssignee = SpeakerAssignee | ParticipantAssignee
"""회의 분석 결과의 담당 참조입니다."""


@dataclass(frozen=True, slots=True)
class PersonAssignee:
    """프로젝트 할 일의 사람 담당입니다. 이름은 서버가 조회 시점에 채운 표시 이름입니다."""

    kind: ParticipantKind
    id: Tsid
    name: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("사람 담당의 표시 이름이 비었습니다")


@dataclass(frozen=True, slots=True)
class SpeakerLabelAssignee:
    """한 사람으로 풀리지 않은 회의 라벨 담당입니다. 그 회의와 화자 라벨을 가리킵니다."""

    note_id: Tsid
    label: str

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("회의 라벨 담당의 라벨이 비었습니다")


type ProjectAssignee = PersonAssignee | SpeakerLabelAssignee
"""프로젝트 할 일의 담당입니다. 서버 지식 조회와 같은 모양입니다."""
