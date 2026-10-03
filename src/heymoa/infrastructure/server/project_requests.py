import logging
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_analysis import ProjectAnalysisRequests
from heymoa.infrastructure.server.meeting_requests import error_code

__all__ = ["HttpProjectAnalysisRequests"]

logger = logging.getLogger(__name__)

REQUEST_GONE = "PROJECT_ANALYSIS_REQUEST_NOT_FOUND"
"""server 가 요청이 없거나 같은 프로젝트·목적의 더 새 요청에 밀렸을 때만 주는 코드입니다.
이것만 메시지를 지워도 되는 404 입니다."""


class HttpProjectAnalysisRequests(ProjectAnalysisRequests):
    def __init__(
        self,
        client: httpx.AsyncClient,
        parse: Callable[[Mapping[str, Any]], ProjectAnalysisRequestDto],
    ) -> None:
        """`parse` 는 요청 스키마입니다. 웹 표면에 있어 진입점이 넘겨 줍니다."""
        self._client = client
        self._parse = parse

    async def fetch(self, request_id: Tsid) -> ProjectAnalysisRequestDto | None:
        response = await self._client.get(f"/internal/v1/project-analyses/{request_id.to_string()}")
        if response.status_code == httpx.codes.NOT_FOUND:
            code = error_code(response)
            if code == REQUEST_GONE:
                return None
            # 롤링 배포 중 옛 server 태스크는 이 경로가 없어 일반 404 를 줍니다. 버리면 요청이 사라집니다.
            logger.warning(
                "프로젝트 분석 요청 본문 조회가 요청 없음이 아닌 404 라 다시 받습니다: status=%d code=%s",
                response.status_code,
                code,
            )
        response.raise_for_status()
        return self._parse(response.json())
