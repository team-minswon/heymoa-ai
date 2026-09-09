import json
from dataclasses import replace
from typing import cast

import httpx
import pytest
from pydantic import ValidationError

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectFailure,
    ProjectPurpose,
    ProjectSuccess,
)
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
from heymoa.infrastructure.agent.analysis.project_links_output import LinksOutput
from heymoa.infrastructure.agent.analysis.project_output import ComparisonOutput
from heymoa.infrastructure.persistence.project_archive import archive_result, snapshot_job
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.schemas.project_callback import ProjectAnalysisCallback
from heymoa.infrastructure.server.schemas.project_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.project_results import (
    ProjectComparisonBody,
    ProjectLinksBody,
)
from tests.unit.application.project_analysis import test_generation as generation
from tests.unit.infrastructure.agent.project_analysis.test_links_output import (
    payload as links_payload,
)
from tests.unit.infrastructure.agent.project_analysis.test_outputs import payload

meeting = generation.meeting
snapshot = generation.snapshot
inputs = generation.inputs


@pytest.fixture
def run(inputs: ProjectInput) -> ProjectRun:
    job = generation.job(inputs)
    request = job.request
    result = ComparisonOutput.model_validate(payload()).to_result(inputs)
    return ProjectRun(
        request.request_id,
        job.run_id,
        job.input_version,
        request.purpose,
        inputs.project.project_id,
        inputs.meeting.note_id if inputs.meeting else None,
        request.callback.url,
        None,
        snapshot_job(job),
        ProjectRunStatus.TERMINAL,
        Tsid(55),
        archive_result(request.purpose, ProjectSuccess(Tsid(56), result)),
    )


def test_미변경과_명시적_해제를_서로_다른_본문으로_전달합니다(run: ProjectRun) -> None:
    body = ProjectAnalysisCallback.of(run).model_dump(mode="json", exclude_unset=True)
    update = body["result"]["updates"][0]
    assert update["assigneeText"] is None and "dueText" not in update
    assert update["content"] == "검토할 최종 내용" and "taskStatus" not in update
    assert (
        update["target"]["type"] == "APPROVED" and update["support"][0]["item"]["type"] == "REVIEW"
    )
    assert body["status"] == "TERMINAL" and body["error"] is None


@pytest.mark.parametrize("field", ["content", "current", "taskStatus"])
def test_내용_현재성_업무상태의_명시적_null은_거절합니다(run: ProjectRun, field: str) -> None:
    body = ProjectAnalysisCallback.of(run).model_dump(mode="json", exclude_unset=True)
    body["result"]["updates"][0][field] = None
    with pytest.raises(ValidationError):
        ProjectAnalysisCallback.model_validate(body)


def test_효과_스키마도_미변경과_nullable을_구분합니다() -> None:
    schema = ProjectComparisonBody.model_json_schema()["$defs"]["_ApprovedUpdateBody"]
    assert schema["properties"]["content"]["type"] == "string"
    assert "content" not in schema["required"] and "default" not in schema["properties"]["content"]
    assert {item.get("type") for item in schema["properties"]["assigneeText"]["anyOf"]} == {
        "string",
        "null",
    }


def test_미종결_실행을_callback으로_만들지_않습니다(run: ProjectRun) -> None:
    with pytest.raises(ValueError):
        ProjectAnalysisCallback.of(replace(run, status=ProjectRunStatus.RUNNING, result=None))


def test_실패_callback은_성공_본문과_버전을_갖지_않습니다(run: ProjectRun) -> None:
    changed = replace(
        run, result=archive_result(run.purpose, ProjectFailure("NOT_READY", "준비 미완료"))
    )
    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    assert (body["outcome"], body["resultVersion"], body["result"], body["error"]["code"]) == (
        "FAILED",
        None,
        None,
        "NOT_READY",
    )


@pytest.mark.parametrize("corrupt", ["version", "purpose", "missing"])
def test_다른_목적이나_손상_보관분을_정상_결과로_바꾸지_않습니다(
    run: ProjectRun, corrupt: str
) -> None:
    assert run.result is not None
    archived = run.result
    assert archived.body is not None
    value = json.loads(archived.body)
    if corrupt == "version":
        value["format_version"] = True
    elif corrupt == "missing":
        del value["updates"]
    else:
        run = replace(run, purpose=ProjectPurpose.CONCEPT_SUMMARY, note_id=None)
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


def test_미등록_관계와_승인_조건도_보관된_표시를_그대로_전달합니다(run: ProjectRun) -> None:
    assert run.result is not None
    archived = run.result
    assert archived.body is not None
    value = json.loads(archived.body)
    update = value["updates"][0]
    value["relations"] = [
        {
            "source": update["support"][0]["item"],
            "target": update["target"],
            "kind": "FUTURE_KIND",
            "label": "새 관계",
            "definition_version": 7,
            "judgment": "UNCERTAIN",
            "reason": "보관한 이유",
            "conditions": "승인 당시 조건",
            "citations": [],
            "approved_evidence": [],
        }
    ]
    changed = replace(run, result=replace(archived, body=json.dumps(value).encode()))
    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    relation = body["result"]["relations"][0]
    assert (
        relation["kind"],
        relation["label"],
        relation["definitionVersion"],
        relation["conditions"],
    ) == ("FUTURE_KIND", "새 관계", 7, "승인 당시 조건")


def test_요약의_원본_설명과_승인_출처를_구분합니다(run: ProjectRun, inputs: ProjectInput) -> None:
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
    changed = replace(
        run,
        purpose=ProjectPurpose.CONCEPT_SUMMARY,
        note_id=None,
        result=archive_result(ProjectPurpose.CONCEPT_SUMMARY, ProjectSuccess(Tsid(56), result)),
    )
    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    sources = body["result"]["statements"][0]["sources"]
    assert [source["type"] for source in sources] == ["DESCRIPTION", "APPROVED"]
    assert sources[1]["item"]["type"] == "APPROVED" and body["noteId"] is None


def test_프로젝트_간_연결_결과도_보관을_거쳐_같은_본문으로_전달합니다(
    run: ProjectRun, inputs: ProjectInput
) -> None:
    """양쪽 근거는 실제 프로젝트 id 와 승인 참조이고, 다음 프로젝트는 미승인 제안 식별자뿐입니다."""
    linked = generation.related(inputs)
    result = LinksOutput.model_validate(links_payload()).to_result(linked)
    changed = replace(
        run,
        purpose=ProjectPurpose.CROSS_PROJECT_LINKS,
        note_id=None,
        result=archive_result(ProjectPurpose.CROSS_PROJECT_LINKS, ProjectSuccess(Tsid(56), result)),
    )

    body = ProjectAnalysisCallback.of(changed).model_dump(mode="json", exclude_unset=True)
    again = ProjectAnalysisCallback.model_validate(body)

    link = body["result"]["links"][0]
    assert (
        link["kind"],
        link["label"],
        link["target"]["projectId"],
        link["target"]["items"][0]["type"],
        body["result"]["proposals"][0]["proposalId"],
        again.result == ProjectAnalysisCallback.of(changed).result,
    ) == ("DEPENDS_ON", "의존", str(Tsid(77)), "APPROVED", "next-1", True)


def test_보관된_연결의_표시_이름을_현재_정의로_다시_쓰지_않습니다(inputs: ProjectInput) -> None:
    """어휘가 바뀐 뒤 옛 결과를 다시 전달하면, 사람이 승인한 그때의 이름이 아니라 지금
    이름이 붙어 나갑니다. 보관 본문의 표시 이름과 정의 버전은 그대로 옮깁니다."""
    result = LinksOutput.model_validate(links_payload()).to_result(generation.related(inputs))
    archived = archive_result(ProjectPurpose.CROSS_PROJECT_LINKS, ProjectSuccess(Tsid(56), result))
    body = json.loads(archived.body or b"{}")
    body["links"][0] |= {"label": "선행", "definition_version": 3}

    parsed = cast(
        ProjectLinksBody,
        parse_archived_result(
            ProjectPurpose.CROSS_PROJECT_LINKS,
            replace(archived, body=json.dumps(body, ensure_ascii=False).encode()),
        ),
    )

    assert (parsed.links[0].label, parsed.links[0].definition_version) == ("선행", 3)
