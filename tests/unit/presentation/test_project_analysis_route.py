"""프로젝트 분석 접수 — 실행을 요청 수명에 묶지 않습니다."""

import asyncio
from typing import Any

import httpx

from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest, ProjectPurpose
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.application.identifiers.tsid import Tsid
from heymoa.presentation.dependencies import STATE_KEY
from tests.doubles.app import app_with
from tests.unit.presentation.test_project_analysis import payload as _payload

payload = _payload


class Blocked:
    """실행이 끝나지 않는 프로젝트 분석입니다."""

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def accept(self, request: ProjectAnalysisRequest) -> ProjectRun:
        return ProjectRun(
            request.request_id,
            Tsid(9),
            "input-1",
            ProjectPurpose.CONCEPT_SUMMARY,
            Tsid(7),
            request.callback.url,
            b"snapshot",
            ProjectRunStatus.ACCEPTED,
            None,
            None,
        )

    async def execute(self, request: ProjectAnalysisRequest) -> None:
        await self.release.wait()


async def test_접수는_실행을_기다리지_않고_202_로_끊고_실행은_종료_때_기다리는_자리에_둡니다(
    payload: dict[str, Any],
) -> None:
    """요청 수명에 묶이면 uvicorn 이 그 실행부터 기다려, 종료 때 큐 받기를 늦게 멈춥니다."""
    project = Blocked()
    app = app_with(project_analysis=project, origins=("https://server.test",))
    services = getattr(app.state, STATE_KEY)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        response = await asyncio.wait_for(c.post("/internal/v1/project-analyses", json=payload), 1)

    assert (response.status_code, services.analyses.running) == (202, 1)
    project.release.set()
    await asyncio.wait_for(services.analyses.drain(), 1)
