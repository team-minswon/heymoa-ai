"""heymoa-server와 주고받는 wire 모델을 담습니다. 원본은 계약(`openapi3-*.yml`)입니다."""

from heymoa.infrastructure.server.schemas.note.context import (
    NoteContextBody,
    WorkspaceNoteBody,
    WorkspaceNotesBody,
)

__all__ = [
    "NoteContextBody",
    "WorkspaceNoteBody",
    "WorkspaceNotesBody",
]
