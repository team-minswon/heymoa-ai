import logging
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisRequests

__all__ = ["HttpMeetingAnalysisRequests", "error_code"]

logger = logging.getLogger(__name__)

REQUEST_GONE = "MEETING_ANALYSIS_REQUEST_NOT_FOUND"
"""server 가 요청·노트가 사라졌을 때만 주는 코드입니다. 이것만 메시지를 지워도 되는 404 입니다."""


class HttpMeetingAnalysisRequests(MeetingAnalysisRequests):
    def __init__(
        self,
        client: httpx.AsyncClient,
        parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequestDto],
    ) -> None:
        """`parse` 는 HTTP 접수와 같은 요청 스키마입니다. 웹 표면에 있어 진입점이 넘겨 줍니다."""
        self._client = client
        self._parse = parse

    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequestDto | None:
        response = await self._client.get(f"/internal/v1/meeting-analyses/{request_id.to_string()}")
        if response.status_code == httpx.codes.NOT_FOUND:
            code = error_code(response)
            if code == REQUEST_GONE:
                return None
            # 롤링 배포 중 옛 server 태스크는 이 경로가 없어 일반 404 를 줍니다. 버리면 요청이 사라집니다.
            logger.warning(
                "회의 분석 요청 본문 조회가 요청 없음이 아닌 404 라 다시 받습니다: status=%d code=%s",
                response.status_code,
                code,
            )
        response.raise_for_status()
        return self._parse(response.json())


def error_code(response: httpx.Response) -> str | None:
    """본문은 로그에 싣지 않습니다. 코드만 꺼냅니다."""
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None
