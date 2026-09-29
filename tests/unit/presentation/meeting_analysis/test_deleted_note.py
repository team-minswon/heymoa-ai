import logging
from typing import Any, cast

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.run import MeetingNoteDeletedError
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.presentation.api.v1.meeting_analyses import _execute


class _Deleted:
    async def execute(self, request: MeetingAnalysisRequest) -> None:
        raise MeetingNoteDeletedError("지운 노트입니다")


class _Request:
    request_id = "0K9GVJT2C4Q2A"


async def test_접수_뒤_노트가_지워지면_ERROR가_아니라_INFO입니다(caplog: Any) -> None:
    """server 가 노트를 지웠습니다. 경보가 울릴 일이 아닙니다 (APP-711)."""
    with caplog.at_level(logging.INFO):
        await _execute(cast(MeetingExecution, _Deleted()), cast(MeetingAnalysisRequest, _Request()))

    assert [r.levelno for r in caplog.records] == [logging.INFO]
