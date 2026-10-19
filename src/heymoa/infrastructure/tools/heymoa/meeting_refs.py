"""회의 헤더에 대화 번호를 붙이고 원본 페이지는 보존합니다."""

from typing import Any

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure
from heymoa.infrastructure.server.schemas.meeting_queries import (
    MeetingLinksQueryBody,
    MeetingQueryBody,
)


def meeting_labels(
    data: Any, references: ChatReferences, source_note_id: str | None
) -> dict[str, Any]:
    try:
        if source_note_id is not None:
            page = MeetingLinksQueryBody.model_validate(data)
            if page.source_note_id != source_note_id:
                raise ValueError("요청한 출발 회의와 응답이 다릅니다")
            headers = page.notes
        else:
            headers = MeetingQueryBody.model_validate(data).meetings
    except ValueError as error:
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE) from error
    labels = {}
    for note in headers:
        label = references.notes.label_of(note.note_id)
        references.named(label, note.title)
        labels[label] = {"noteId": note.note_id}
    return {"references": labels, **data}
