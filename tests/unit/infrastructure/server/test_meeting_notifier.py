import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.meeting_analysis.project_relation import FieldChangeDto, TaskChangeDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.schemas.meeting_callback import MeetingAnalysisCallback
from heymoa.infrastructure.server.schemas.meeting_results import MeetingSummaryBody
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest
from tests.unit.infrastructure.persistence.test_meeting_archive import summary


# 같은 보관 fixture로 형식 변환·전달 실패·토큰 경계를 함께 대조합니다.
@pytest.fixture
def run() -> MeetingAnalysisRunDto:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/request.json"
    wire = CreateMeetingAnalysisRequest.model_validate_json(path.read_text())
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    source = request.inputs.proposals[0].reference
    relations = RelationResultDto(
        task_changes=(
            TaskChangeDto(
                source,
                ApprovedReferenceDto(Tsid(50), 1),
                None,
                None,
                FieldChangeDto(None),
                "기한을 비웁니다",
                (Tsid(31),),
            ),
        )
    )
    return MeetingAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-version",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}),
        str(wire.callback_url),
        b"private-input",
        MeetingRunStatus.TERMINAL,
        Tsid(3),
        (
            archive_region(AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(90), relations)),
            archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(92), summary())),
        ),
        request.inputs.note_id,
        request.inputs.project_id,
    )


async def _deliver(
    run: MeetingAnalysisRunDto, *, status: int = 204, token: str | None = None
) -> list[httpx.Request]:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, headers={"location": "https://other.test/"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond),
        follow_redirects=True,
        headers={INTERNAL_TOKEN_HEADER: "client-default"},
    ) as client:
        await HttpMeetingResultNotifier(client).notify(run, CallbackTarget(run.callback_url, token))
    return seen


async def test_보관_결과를_camelCase로_정확히_전달합니다(run: MeetingAnalysisRunDto) -> None:
    request = (await _deliver(run))[0]
    body = json.loads(request.content)
    assert request.method == "POST" and str(request.url) == run.callback_url
    assert (body["schemaVersion"], body["runId"], body["inputVersion"], body["status"]) == (
        2,
        str(run.run_id),
        run.input_version,
        "TERMINAL",
    )
    assert {"requestId", "noteId", "projectId", "requestedRegions"}.isdisjoint(body)
    relations = _region(body, "RELATIONS")
    assert relations["resultVersion"] == str(Tsid(90))
    assert relations["result"]["taskChanges"][0]["proposal"] == {
        "proposalId": str(Tsid(10)),
        "revision": 1,
    }
    assert (
        "format_version" not in request.content.decode()
        and "private-input" not in request.content.decode()
    )


async def test_부분_실패는_요청한_영역만_전달합니다(run: MeetingAnalysisRunDto) -> None:
    failure = ArchivedRegionDto(
        AnalysisRegion.EVALUATION,
        None,
        None,
        RegionFailureDto("EXECUTION_INTERRUPTED", "중단됐습니다."),
    )
    retry = replace(
        run,
        run_id=Tsid(4),
        requested=frozenset({AnalysisRegion.EVALUATION}),
        results=(failure,),
    )
    body = json.loads((await _deliver(retry))[0].content)
    assert body["regions"] == [
        {
            "region": "EVALUATION",
            "status": "FAILED",
            "error": {"code": "EXECUTION_INTERRUPTED", "message": "중단됐습니다."},
        }
    ]


@pytest.mark.parametrize("status", [200, 202, 301, 307, 401, 403, 500])
async def test_204가_아니면_재시도와_redirect없이_실패를_전파합니다(
    run: MeetingAnalysisRunDto, status: int
) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, headers={"location": "https://other.test/"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpMeetingResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )
    assert len(calls) == 1


def _rejecting(status: int, code: str | None) -> httpx.MockTransport:
    body = {"success": False, "error": {"code": code, "message": "거절"}} if code else None
    return httpx.MockTransport(lambda request: httpx.Response(status, json=body))


@pytest.mark.parametrize(("status", "code"), [(400, "BAD_REQUEST"), (404, "PROJECT_NOT_FOUND")])
async def test_다시_보내도_같은_거절은_로그를_남기고_끝냅니다(
    run: MeetingAnalysisRunDto, caplog: pytest.LogCaptureFixture, status: int, code: str | None
) -> None:
    async with httpx.AsyncClient(transport=_rejecting(status, code)) as client:
        with caplog.at_level(logging.WARNING):
            await HttpMeetingResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )

    [record] = caplog.records
    assert record.levelno == (logging.WARNING if status == 404 else logging.ERROR)
    message = record.getMessage()
    assert f"run_id={run.run_id}" in message and f"note_id={run.note_id}" in message
    assert f"status={status}" in message
    if code:
        assert f"code={code}" in message


async def test_범용_409_는_닫지_않고_올립니다(run: MeetingAnalysisRunDto) -> None:
    body = {"success": False, "error": {"code": "CONFLICT", "message": "충돌"}}
    transport = httpx.MockTransport(lambda request: httpx.Response(409, json=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpMeetingResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )


async def test_시간_초과는_삼키지_않고_올립니다(run: MeetingAnalysisRunDto) -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("느립니다", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(httpx.ReadTimeout):
            await HttpMeetingResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )


async def test_target에_없는_토큰은_client_기본값에서도_상속하지_않습니다(
    run: MeetingAnalysisRunDto,
) -> None:
    assert INTERNAL_TOKEN_HEADER not in (await _deliver(run))[0].headers
    value = str(Tsid(999))
    assert (await _deliver(run, token=value))[0].headers[INTERNAL_TOKEN_HEADER] == value


@pytest.mark.parametrize("change", ["json", "version", "missing", "running"])
async def test_종결이나_보관_복원_오류는_HTTP_전에_실패합니다(
    run: MeetingAnalysisRunDto, change: str
) -> None:
    if change == "running":
        run = replace(run, status=MeetingRunStatus.RUNNING, results=(run.results[0],))
    else:
        assert run.results[0].body is not None
        value = json.loads(run.results[0].body)
        if change == "version":
            value["format_version"] = 99
        elif change == "missing":
            del value["task_changes"][0]["proposal"]
        body = b"broken-json" if change == "json" else json.dumps(value).encode()
        run = replace(run, results=(replace(run.results[0], body=body), run.results[1]))
    calls = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(ValueError):
            await HttpMeetingResultNotifier(client).notify(
                run, CallbackTarget(run.callback_url, None)
            )
    assert not calls


@pytest.mark.parametrize("version", [None, True, "1", 0])
def test_알_수_없는_보관_버전을_초기_형식으로_읽지_않습니다(
    run: MeetingAnalysisRunDto, version: Any
) -> None:
    original = run.results[0]
    assert original.body is not None
    body = json.loads(original.body)
    body["format_version"] = version
    changed = replace(
        run, results=(replace(original, body=json.dumps(body).encode()), run.results[1])
    )
    with pytest.raises(ValueError, match="보관 형식"):
        MeetingAnalysisCallback.as_terminal(changed)


@pytest.mark.parametrize("field", ["task_changes", "project_relations"])
@pytest.mark.parametrize("value", ["broken", None, [None]])
def test_필드_형식_손상은_일관된_복원_오류입니다(
    run: MeetingAnalysisRunDto, field: str, value: Any
) -> None:
    original = run.results[0]
    assert original.body is not None
    body = json.loads(original.body)
    body[field] = value
    changed = replace(
        run, results=(replace(original, body=json.dumps(body).encode()), run.results[1])
    )
    with pytest.raises(ValueError, match="보관 결과의 필드 형식"):
        MeetingAnalysisCallback.as_terminal(changed)


async def test_관계만_실패해도_요약_성공을_전달합니다(run: MeetingAnalysisRunDto) -> None:
    failure = archive_region(
        AnalysisRegion.RELATIONS, RegionFailureDto("INVALID_OUTPUT", "관계 검증에 실패했습니다.")
    )
    body = json.loads((await _deliver(replace(run, results=(failure, run.results[1]))))[0].content)
    assert [item["status"] for item in body["regions"]] == ["FAILED", "SUCCEEDED"]


async def test_정상_빈_관계를_실패와_구별합니다(run: MeetingAnalysisRunDto) -> None:
    relations = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(90), RelationResultDto())
    )
    only = replace(run, requested=frozenset({AnalysisRegion.RELATIONS}), results=(relations,))
    body = json.loads((await _deliver(only))[0].content)
    assert [item["status"] for item in body["regions"]] == ["SUCCEEDED"]
    assert body["regions"][0]["result"] == {
        "projectRelations": [],
        "taskChanges": [],
        "meetingLinks": [],
        "agendaLinks": [],
    }


# f242c591의 writer·관계 schema로 생성한 보관 본문입니다.
_LEGACY_RESULT = (
    b'{"contexts":[{"citations":["000000000000Z"],"explanation":"\xec\xba\x90\xec\x8b\x9c \xeb\x8f\x84\xec'
    b'\x9e\x85 \xeb\xb0\xb0\xea\xb2\xbd\xec\x9e\x85\xeb\x8b\x88\xeb\x8b\xa4.","judgment":"PROPOSED","proposal":{"id":"000000000'
    b'000A","revision":1}}],"relations":[{"citations":["000000000000Z"],"def'
    b'initionVersion":1,"judgment":"PROPOSED","kind":"EXECUTES","label":"\xec\x8b\xa4'
    b'\xed\x96\x89\xec\x9c\xbc\xeb\xa1\x9c \xea\xb5\xac\xec\xb2\xb4\xed\x99\x94","reason":"\xea\xb2\xb0\xec\xa0\x95\xec\x9d\x84 \xec\x8b\xa4\xed\x96\x89\xed\x95\xa9\xeb\x8b\x88\xeb\x8b\xa4.","source":{"'
    b'proposalId":"000000000000A","revision":1},"target":{"proposalId":"0000'
    b'00000000B","revision":2}}]}'
)


async def test_옛_보관본의_회의_안_관계와_맥락은_보내지_않습니다(
    run: MeetingAnalysisRunDto,
) -> None:
    original = replace(run.results[0], body=_LEGACY_RESULT)
    sent = json.loads((await _deliver(replace(run, results=(original, run.results[1]))))[0].content)
    assert _region(sent, "RELATIONS")["result"] == {
        "projectRelations": [],
        "taskChanges": [],
        "meetingLinks": [],
        "agendaLinks": [],
    }


async def test_요약_성공_본문은_camelCase_로_전달합니다(run: MeetingAnalysisRunDto) -> None:
    body = json.loads((await _deliver(run))[0].content)
    summary_body = body["regions"][1]
    section = summary_body["result"]["sections"][0]
    assert (summary_body["region"], summary_body["resultVersion"]) == ("SUMMARY", str(Tsid(92)))
    assert (summary_body["result"]["headline"], section["openItems"], section["proposalIds"]) == (
        "한 줄",
        [],
        [str(Tsid(2)), str(Tsid(3))],
    )


async def test_요약_결과_최상위에_asOfSequence_를_싣습니다(run: MeetingAnalysisRunDto) -> None:
    result = _region(json.loads((await _deliver(run))[0].content), "SUMMARY")["result"]

    assert result["asOfSequence"] == 120


async def _progress(
    run: MeetingAnalysisRunDto,
    *,
    status: int = 204,
    conflicts: list[tuple[str, str | None]] | None = None,
    body: Any = None,
) -> list[httpx.Request]:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    sink = [] if conflicts is None else conflicts
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        notifier = HttpMeetingResultNotifier(
            client, report_conflict=lambda state, code: sink.append((state, code))
        )
        await notifier.notify_progress(run, CallbackTarget(run.callback_url, None))
    return seen


async def test_진행_콜백은_정해진_영역만_RUNNING_으로_보냅니다(run: MeetingAnalysisRunDto) -> None:
    running = replace(run, status=MeetingRunStatus.RUNNING, results=(run.results[1],))
    body = json.loads((await _progress(running))[0].content)
    assert (body["status"], [item["region"] for item in body["regions"]]) == (
        "RUNNING",
        ["SUMMARY"],
    )


async def test_정해진_영역이_없으면_진행_콜백을_보내지_않습니다(run: MeetingAnalysisRunDto) -> None:
    running = replace(run, status=MeetingRunStatus.RUNNING, results=())
    with pytest.raises(ValueError, match="정해진 영역"):
        await _progress(running)


async def test_server_가_불변_보장_충돌_409_를_주면_경고와_지표만_남기고_올리지_않습니다(
    run: MeetingAnalysisRunDto, caplog: pytest.LogCaptureFixture
) -> None:
    conflicts: list[tuple[str, str | None]] = []
    running = replace(run, status=MeetingRunStatus.RUNNING, results=(run.results[1],))
    body = {"success": False, "error": {"code": "MEETING_ANALYSIS_CONFLICT", "message": "x"}}
    with caplog.at_level(logging.WARNING):
        await _progress(running, status=409, conflicts=conflicts, body=body)
    assert (conflicts, [r.levelno for r in caplog.records]) == (
        [("RUNNING", "MEETING_ANALYSIS_CONFLICT")],
        [logging.WARNING],
    )
    assert "code=MEETING_ANALYSIS_CONFLICT" in caplog.text


async def test_종결_콜백의_409_도_경고와_지표만_남깁니다(run: MeetingAnalysisRunDto) -> None:
    conflicts: list[tuple[str, str | None]] = []
    transport = httpx.MockTransport(lambda request: httpx.Response(409))
    async with httpx.AsyncClient(transport=transport) as client:
        notifier = HttpMeetingResultNotifier(
            client, report_conflict=lambda state, code: conflicts.append((state, code))
        )
        await notifier.notify(run, CallbackTarget(run.callback_url, None))
    assert conflicts == [("TERMINAL", None)]


def _region(body: dict[str, Any], name: str) -> dict[str, Any]:
    """영역 순서는 계약상 뜻이 없어 이름으로 고릅니다."""
    return next(item for item in body["regions"] if item["region"] == name)


def test_안건_한_줄_요약이_없으면_칸을_싣지_않습니다() -> None:
    """이 칸을 모르는 server 는 callback 전체를 거절합니다(APP-1074 전)."""
    section = MeetingSummaryBody.model_validate(
        {
            "headline": None,
            "decisions": [],
            "sections": [
                {
                    "ref": "new-1",
                    "title": "안건",
                    "completed": False,
                    "proposalIds": [],
                    "description": [],
                    "conclusions": [],
                    "openItems": [],
                }
            ],
        }
    ).model_dump(mode="json")["sections"][0]
    assert "summary" not in section
