import logging
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisRequests
from heymoa.infrastructure.server.schemas.envelope import error_code

__all__ = ["HttpMeetingAnalysisRequests"]

logger = logging.getLogger(__name__)

REQUEST_GONE = "MEETING_ANALYSIS_REQUEST_NOT_FOUND"
"""요청이나 노트가 사라졌을 때 server 가 주는 오류 코드입니다."""


class HttpMeetingAnalysisRequests(MeetingAnalysisRequests):
    def __init__(
        self,
        client: httpx.AsyncClient,
        parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequestDto],
    ) -> None:
        """회의 분석 요청 본문을 server 에서 읽는 어댑터를 만듭니다.

        Args:
            client: 내부 API 클라이언트입니다.
            parse: 응답 본문을 요청 DTO 로 바꿉니다. HTTP 접수와 같은 스키마입니다.
        """
        self._client = client
        self._parse = parse

    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequestDto | None:
        response = await self._client.get(f"/internal/v1/meeting-analyses/{request_id.to_string()}")
        if response.status_code == httpx.codes.NOT_FOUND:
            code = error_code(response)
            if code == REQUEST_GONE:
                return None
            logger.warning(
                "회의 분석 요청 본문 조회가 요청 없음이 아닌 404 라 다시 받습니다: status=%d code=%s",
                response.status_code,
                code,
            )
        response.raise_for_status()
        return self._parse(response.json())
