import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextAdditionDto,
    EvaluationAxis,
    EvaluationObservationDto,
    EvaluationResultDto,
    MeetingRelationDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.schemas.meeting_callback import MeetingAnalysisCallback
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest
from tests.unit.infrastructure.persistence.test_meeting_archive import summary


# 같은 보관 fixture로 형식 변환·전달 실패·토큰 경계를 함께 대조합니다.
@pytest.fixture
def run() -> MeetingAnalysisRunDto:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/request.json"
    wire = CreateMeetingAnalysisRequest.model_validate_json(path.read_text())
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    source, target = (item.reference for item in request.inputs.proposals)
    relation = MeetingRelationDto(
        source,
        target,
        MeetingRelationKind.IMPLEMENTS,
        RelationJudgment.PROPOSED,
        "결정을 실행합니다.",
        (Tsid(31),),
        "결정 실행",
        1,
    )
    relations = RelationResultDto(
        (
            ContextAdditionDto(
                source, "캐시 도입 배경입니다.", (Tsid(31),), RelationJudgment.PROPOSED
            ),
        ),
        (relation,),
    )
    evaluation = EvaluationResultDto(
        (
            EvaluationObservationDto(
                EvaluationAxis.DECISION_CLARITY,
                "도입은 명확합니다.",
                "적용 범위를 적어 주세요.",
                (source,),
                (Tsid(31),),
            ),
        ),
        "현재 회의",
        "명확성",
    )
    return MeetingAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-version",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        str(wire.callback_url),
        b"private-input",
        MeetingRunStatus.TERMINAL,
        Tsid(3),
        (
            archive_region(AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(90), relations)),
            archive_region(AnalysisRegion.EVALUATION, RegionSuccessDto(Tsid(91), evaluation)),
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
    assert body["requestId"] == str(run.request_id) and body["runId"] == str(run.run_id)
    assert body["status"] == "TERMINAL"
    assert {"previousRunId", "retainedResults"}.isdisjoint(body)
    relations, evaluation = body["regions"]
    assert relations["resultVersion"] == str(Tsid(90))
    assert relations["result"]["relations"][0]["source"] == {
        "proposalId": str(Tsid(10)),
        "revision": 1,
    }
    assert relations["result"]["relations"][0]["target"]["revision"] == 2
    assert relations["result"]["contexts"][0]["proposal"]["proposalId"] == str(Tsid(10))
    assert evaluation["result"]["observations"][0]["proposals"][0]["proposalId"] == str(Tsid(10))
    assert evaluation["result"]["unavailableReason"] is None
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


@pytest.mark.parametrize("legacy", [False, True])
async def test_미등록_kind와_보관된_표시_이름을_보존합니다(
    run: MeetingAnalysisRunDto, legacy: bool
) -> None:
    original = run.results[0]
    assert original.body is not None
    body = json.loads(original.body)
    relation = body["relations"][0]
    relation.update(kind="FUTURE_RELATION", label="과거 표시 이름", definition_version=7)
    if legacy:
        body.pop("format_version")
        for key in ("source", "target"):
            relation[key]["proposalId"] = relation[key].pop("id")
        relation["definitionVersion"] = relation.pop("definition_version")
    changed = replace(
        run, results=(replace(original, body=json.dumps(body).encode()), run.results[1])
    )
    sent = json.loads((await _deliver(changed))[0].content)["regions"][0]["result"]["relations"][0]
    assert (sent["kind"], sent["label"], sent["definitionVersion"]) == (
        "FUTURE_RELATION",
        "과거 표시 이름",
        7,
    )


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


@pytest.mark.parametrize(
    ("status", "code"), [(400, "BAD_REQUEST"), (404, "PROJECT_NOT_FOUND"), (409, None)]
)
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


@pytest.mark.parametrize("change", ["json", "version", "missing", "running", "missing_metadata"])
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
            del value["contexts"]
        elif change == "missing_metadata":
            del value["relations"][0]["label"]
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
        MeetingAnalysisCallback.of(changed)


@pytest.mark.parametrize("field", ["contexts", "relations"])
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
        MeetingAnalysisCallback.of(changed)


async def test_관계만_실패해도_평가_성공을_전달합니다(run: MeetingAnalysisRunDto) -> None:
    failure = archive_region(
        AnalysisRegion.RELATIONS, RegionFailureDto("INVALID_OUTPUT", "관계 검증에 실패했습니다.")
    )
    body = json.loads((await _deliver(replace(run, results=(failure, run.results[1]))))[0].content)
    assert [item["status"] for item in body["regions"]] == ["FAILED", "SUCCEEDED"]
    assert body["requestedRegions"] == [item["region"] for item in body["regions"]]


async def test_정상_빈_관계와_평가_불가를_실패와_구별합니다(run: MeetingAnalysisRunDto) -> None:
    relations = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(90), RelationResultDto((), ()))
    )
    evaluation = archive_region(
        AnalysisRegion.EVALUATION,
        RegionSuccessDto(
            Tsid(91), EvaluationResultDto((), "현재 회의", "명확성", "평가할 근거가 없습니다.")
        ),
    )
    body = json.loads((await _deliver(replace(run, results=(relations, evaluation))))[0].content)
    assert [item["status"] for item in body["regions"]] == ["SUCCEEDED", "SUCCEEDED"]
    assert body["regions"][0]["result"] == {
        "contexts": [],
        "relations": [],
        "assignments": [],
        "projectRelations": [],
        "taskChanges": [],
    }
    assert body["regions"][1]["result"]["observations"] == []
    assert body["regions"][1]["result"]["unavailableReason"] == "평가할 근거가 없습니다."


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


async def test_초기_writer의_실제_보관_본문을_재전달합니다(run: MeetingAnalysisRunDto) -> None:
    original = replace(run.results[0], body=_LEGACY_RESULT)
    sent = json.loads((await _deliver(replace(run, results=(original, run.results[1]))))[0].content)
    expected = MeetingAnalysisCallback.of(run).model_dump(mode="json")
    # 옛 어휘로 보관한 관계는 그때의 종류와 이름 그대로 다시 나갑니다.
    expected["regions"][0]["result"]["relations"][0].update(
        kind="EXECUTES", label="실행으로 구체화"
    )
    assert sent == expected


async def test_요약_성공_본문은_camelCase_로_전달하고_영역_셋을_싣습니다(
    run: MeetingAnalysisRunDto,
) -> None:
    with_summary = replace(
        run,
        requested=frozenset(AnalysisRegion),
        results=(
            *run.results,
            archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(92), summary())),
        ),
    )
    body = json.loads((await _deliver(with_summary))[0].content)
    summary_body = body["regions"][2]
    cluster = summary_body["result"]["clusters"][0]
    assert (body["requestedRegions"], summary_body["region"], summary_body["resultVersion"]) == (
        ["RELATIONS", "EVALUATION", "SUMMARY"],
        "SUMMARY",
        str(Tsid(92)),
    )
    assert (
        cluster["signals"]["agendaSequence"],
        cluster["members"][1]["proposal"]["proposalId"],
    ) == (4, str(Tsid(3)))
    assert summary_body["result"]["paragraphs"][0]["slots"]["decisions"][0]["insights"][0] == {
        "proposalId": str(Tsid(3)),
        "revision": 2,
    }
