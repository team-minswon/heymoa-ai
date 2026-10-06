import json
import logging
from dataclasses import replace

import httpx
import pytest

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.job import ProjectFailureDto, ProjectSuccessDto
from heymoa.application.dto.project_analysis.run import ProjectAnalysisRunDto, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSourceDto,
    DescriptionSourceDto,
    ProjectSummaryDto,
    SummarySection,
    SummaryStatementDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.runs.project_archive import archive_result, snapshot_job
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.schemas.project_callback import ProjectAnalysisCallback
from tests.unit.application.project_analysis import test_generation as generation

snapshot = generation.snapshot
inputs = generation.inputs


@pytest.fixture
def run(inputs: ProjectInputDto) -> ProjectAnalysisRunDto:
    job = generation.job(inputs)
    request = job.request
    item = inputs.project.items[0]
    result = ProjectSummaryDto(
        (
            SummaryStatementDto(
                SummarySection.DIRECTION,
                "현재 방향",
                "원본 설명",
                (
                    DescriptionSourceDto(inputs.project.description_revision),
                    ApprovedSourceDto(item.reference, item.evidence),
                ),
            ),
        ),
        "원본 기준",
    )
    return ProjectAnalysisRunDto(
        request.request_id,
        job.run_id,
        job.input_version,
        request.purpose,
        inputs.project.project_id,
        request.callback.url,
        snapshot_job(job),
        ProjectRunStatus.TERMINAL,
        Tsid(55),
        archive_result(ProjectSuccessDto(Tsid(56), result)),
    )


def test_요약의_원본_설명과_승인_출처를_구분합니다(run: ProjectAnalysisRunDto) -> None:
    body = ProjectAnalysisCallback.of(run).model_dump(mode="json", exclude_unset=True)
    sources = body["result"]["statements"][0]["sources"]
    assert [source["type"] for source in sources] == ["DESCRIPTION", "APPROVED"]
    assert sources[1]["item"]["type"] == "APPROVED"


def test_요청이_이미_아는_요청_식별자와_회의_칸은_싣지_않습니다(run: ProjectAnalysisRunDto) -> None:
    body = ProjectAnalysisCallback.of(run).model_dump(mode="json")
    assert {"requestId", "noteId"}.isdisjoint(body)


def test_미종결_실행을_callback으로_만들지_않습니다(run: ProjectAnalysisRunDto) -> None:
    with pytest.raises(ValueError):
        ProjectAnalysisCallback.of(replace(run, status=ProjectRunStatus.RUNNING, result=None))


def test_실패_callback은_성공_본문과_버전을_갖지_않습니다(run: ProjectAnalysisRunDto) -> None:
    changed = replace(run, result=archive_result(ProjectFailureDto("NOT_READY", "준비 미완료")))
    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    assert (body["outcome"], body["resultVersion"], body["result"], body["error"]["code"]) == (
        "FAILED",
        None,
        None,
        "NOT_READY",
    )


@pytest.mark.parametrize("corrupt", ["version", "missing"])
def test_손상_보관분을_정상_결과로_바꾸지_않습니다(
    run: ProjectAnalysisRunDto, corrupt: str
) -> None:
    assert run.result is not None
    archived = run.result
    assert archived.body is not None
    value = json.loads(archived.body)
    if corrupt == "version":
        value["format_version"] = True
    else:
        del value["statements"]
    run = replace(run, result=replace(archived, body=json.dumps(value).encode()))
    with pytest.raises(ValueError):
        ProjectAnalysisCallback.of(run)


async def test_동일_보관분의_HTTP_재전달은_같은_바이트입니다(run: ProjectAnalysisRunDto) -> None:
    requests = []

    def receive(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(204)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(receive), headers={"X-Internal-Token": "unrelated"}
    ) as client:
        notifier = HttpProjectResultNotifier(client)
        target = CallbackTarget(run.callback_url, None)
        await notifier.notify(run, target)
        await notifier.notify(run, target)
    assert requests[0].content == requests[1].content
    assert "X-Internal-Token" not in requests[0].headers


@pytest.mark.parametrize("status", [200, 202, 301, 401, 403, 500])
async def test_204_이외는_ACK가_아니며_redirect도_따르지_않습니다(
    run: ProjectAnalysisRunDto, status: int
) -> None:
    requests = []

    def receive(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, headers={"Location": "https://untrusted.test"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(receive), follow_redirects=True
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpProjectResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("status", "code"), [(400, "BAD_REQUEST"), (404, "PROJECT_NOT_FOUND"), (409, None)]
)
async def test_다시_보내도_같은_거절은_로그를_남기고_끝냅니다(
    run: ProjectAnalysisRunDto, caplog: pytest.LogCaptureFixture, status: int, code: str | None
) -> None:
    body = {"success": False, "error": {"code": code, "message": "거절"}} if code else None
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with caplog.at_level(logging.WARNING):
            await HttpProjectResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )

    [record] = caplog.records
    assert record.levelno == (logging.WARNING if status == 404 else logging.ERROR)
    message = record.getMessage()
    assert f"run_id={run.run_id}" in message and f"status={status}" in message
    if code:
        assert f"code={code}" in message


async def test_범용_409_는_닫지_않고_올립니다(run: ProjectAnalysisRunDto) -> None:
    body = {"success": False, "error": {"code": "CONFLICT", "message": "충돌"}}
    transport = httpx.MockTransport(lambda request: httpx.Response(409, json=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpProjectResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )


async def test_시간_초과는_삼키지_않고_올립니다(run: ProjectAnalysisRunDto) -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("느립니다", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(httpx.ReadTimeout):
            await HttpProjectResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )
