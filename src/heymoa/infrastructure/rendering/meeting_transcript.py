"""회의 판정 입력들이 함께 싣는 발화·화자·참여자 목록입니다. 번호는 회의 전체의 번호표입니다."""

from collections.abc import Container
from typing import Any

from heymoa.application.dto.assignee import ParticipantAssigneeDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.assignments import participant_table

__all__ = ["render_participants", "render_speakers", "render_utterances"]


def render_utterances(meeting: MeetingInputDto, shown: Container[Tsid]) -> list[dict[str, Any]]:
    """`shown` 에 든 발화만 원본 순서로 싣습니다."""
    utterances = meeting.utterance_numbers()
    speakers = meeting.speaker_numbers()
    return [
        {
            "number": utterances.number_of(item.id),
            "text": item.text,
            "speaker": speakers.number_of(item.speaker_id)
            if item.speaker_id is not None and item.speaker_id in speakers
            else None,
        }
        for item in meeting.utterances
        if item.id in shown
    ]


def render_speakers(meeting: MeetingInputDto) -> list[dict[str, Any]]:
    speakers = meeting.speaker_numbers()
    return [{"number": speakers.number_of(item.id), "name": item.name} for item in meeting.speakers]


def render_participants(meeting: MeetingInputDto) -> list[dict[str, Any]]:
    """참여자는 이름만 보이고 id 는 코드가 번호표에서 되돌립니다."""
    participants = participant_table(meeting)
    return [
        {
            "number": participants.number_of(ParticipantAssigneeDto(item.kind, item.id)),
            "name": item.name,
        }
        for item in meeting.participants
    ]
