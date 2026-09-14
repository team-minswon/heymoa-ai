import json
from dataclasses import replace

import httpx
import pytest

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import ProjectFailure, ProjectSuccess
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    DescriptionSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.project_archive import archive_result, snapshot_job
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.schemas.project_callback import ProjectAnalysisCallback
from tests.unit.application.project_analysis import test_generation as generation

snapshot = generation.snapshot
inputs = generation.inputs


@pytest.fixture
def run(inputs: ProjectInput) -> ProjectRun:
    job = generation.job(inputs)
    request = job.request
    item = inputs.project.items[0]
    result = ProjectSummary(
        (
            SummaryStatement(
                SummarySection.DIRECTION,
                "현재 방향",
                "원본 설명",
                (
                    DescriptionSource(inputs.project.description_revision),
                    ApprovedSource(item.reference, item.evidence),
                ),
            ),
        ),
        "원본 기준",
    )
    return ProjectRun(
        request.request_id,
        job.run_id,
        job.input_version,
        request.purpose,
        inputs.project.project_id,
        request.callback.url,
        None,
        snapshot_job(job),
        ProjectRunStatus.TERMINAL,
        Tsid(55),
        archive_result(ProjectSuccess(Tsid(56), result)),
    )


def test_요약의_원본_설명과_승인_출처를_구분합니다(run: ProjectRun) -> None:
    body = ProjectAnalysisCallback.of(run).model_dump(mode="json", exclude_unset=True)
    sources = body["result"]["statements"][0]["sources"]
    assert [source["type"] for source in sources] == ["DESCRIPTION", "APPROVED"]
    assert sources[1]["item"]["type"] == "APPROVED" and body["noteId"] is None


def test_미종결_실행을_callback으로_만들지_않습니다(run: ProjectRun) -> None:
    with pytest.raises(ValueError):
        ProjectAnalysisCallback.of(replace(run, status=ProjectRunStatus.RUNNING, result=None))


def test_실패_callback은_성공_본문과_버전을_갖지_않습니다(run: ProjectRun) -> None:
    changed = replace(run, result=archive_result(ProjectFailure("NOT_READY", "준비 미완료")))
    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    assert (body["outcome"], body["resultVersion"], body["result"], body["error"]["code"]) == (
        "FAILED",
        None,
        None,
        "NOT_READY",
    )


@pytest.mark.parametrize("corrupt", ["version", "missing"])
def test_손상_보관분을_정상_결과로_바꾸지_않습니다(run: ProjectRun, corrupt: str) -> None:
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


async def test_동일_보관분의_HTTP_재전달은_같은_바이트입니다(run: ProjectRun) -> None:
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


@pytest.mark.parametrize("status", [200, 202, 301, 401, 500])
async def test_204_이외는_ACK가_아니며_redirect도_따르지_않습니다(
    run: ProjectRun, status: int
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
