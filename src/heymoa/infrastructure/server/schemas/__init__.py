"""heymoa-server와 주고받는 wire 포맷. 원본은 계약(`openapi3-*.yml`)이다.

계약별로 파일을 나눈다. 노트 조회와 분석 callback은 다른 이유로 바뀐다.

`application/dto/`로 올리지 않는 이유는 camelCase와 `{success,data,error}` 봉투가
계약의 모양이고, application이 그것을 알면 계약이 바뀔 때마다 안쪽이 흔들리기 때문이다.
"""

from heymoa.infrastructure.server.schemas.callback import (
    AnalysisErrorBody,
    FailedCallback,
    SucceededCallback,
)
from heymoa.infrastructure.server.schemas.context import (
    NoteContextBody,
    WorkspaceNoteBody,
    WorkspaceNotesBody,
)

__all__ = [
    "AnalysisErrorBody",
    "FailedCallback",
    "NoteContextBody",
    "SucceededCallback",
    "WorkspaceNoteBody",
    "WorkspaceNotesBody",
]
