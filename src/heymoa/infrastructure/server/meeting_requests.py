from collections.abc import Callable, Mapping
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisRequests

__all__ = ["HttpMeetingAnalysisRequests"]


class HttpMeetingAnalysisRequests(MeetingAnalysisRequests):
    def __init__(
        self,
        client: httpx.AsyncClient,
        parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequest],
    ) -> None:
        """`parse` 는 HTTP 접수와 같은 요청 스키마입니다. 웹 표면에 있어 진입점이 넘겨 줍니다."""
        self._client = client
        self._parse = parse

    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequest | None:
        response = await self._client.get(f"/internal/v1/meeting-analyses/{request_id.to_string()}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return self._parse(response.json())
