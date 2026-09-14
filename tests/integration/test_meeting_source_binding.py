import json
from typing import Any

import httpx
import pytest

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid
from heymoa.application.policies.meeting_analysis import ReadinessWaitPolicy
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from tests.doubles.app import app_with
from tests.doubles.ports import EmptyProjects, idle_indexing
from tests.integration import test_meeting_routes as routes
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

factory = routes.factory
payload = routes.payload


class _Progress:
    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        return AnalysisProgress(
            LiveProgress(note_id, 1, 1),
            (AnalysisAttempt(Tsid(300), note_id, 1, 1, AttemptStatus.PROCESSED),),
        )


@pytest.fixture
async def setup(factory: Any, payload: Any) -> Any:
    payload["requestedRegions"] = ["RELATIONS"]
    model = Model(
        {
            "contexts": [],
            "executes": [],
            "background": [],
            "resolves": [],
            "explains": [],
            "responds_to": [],
            "belongs_to": [],
            "reports_progress": [],
            "supports_decision": [],
        },
        replies={"AssignmentOutput": {"assignments": []}},
    )
    callbacks: list[bytes] = []
    runs = PgMeetingRuns(factory)

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = MeetingExecution(
            runs,
            PgSingleFlight(factory.kw["bind"]),
            MeetingGeneration(
                MeetingReadinessCheck(
                    _Progress(), ReadinessWaitPolicy(timeout_seconds=0, interval_seconds=1)
                ),
                build(model),
                result_version_factory=new_tsid,
                projects=EmptyProjects(),
                assignment_window=3,
            ),
            HttpMeetingResultNotifier(remote),
            identifier_factory=new_tsid,
            input_version_factory=input_version,
            indexing=idle_indexing(),
            indexing_timeout_seconds=1.0,
        )
        app = app_with(meeting_analysis=service, origins=("https://server.test",))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, model, callbacks, runs


@pytest.mark.parametrize("target", ["000000000000Z", "0000000000999"])
async def test_화자_대상_검증을_통과한_원본만_모델에_전달하고_실행에_보관합니다(
    setup: Any, payload: Any, target: str
) -> None:
    client, model, callbacks, runs = setup
    payload["inputs"]["read"].update(
        transcriptRevision=None,
        speakerRevision=None,
        speakerSourceRevision=None,
        speakerSourceSegmentIds=[target],
    )
    accepted = await client.post(routes.URL, json=payload)
    terminal = await client.post(routes.URL, json=payload)
    stored = await runs.load(parse_tsid(accepted.json()["runId"]))
    relations = model.sent.get("RelationOutput")
    rendered = json.loads(relations[-1].content) if relations else None
    result = terminal.json()["regions"][0]
    assert (
        accepted.status_code,
        terminal.status_code,
        json.loads(stored.snapshot)["inputs"]["read"].get("speaker_source_segment_ids"),
        result["status"],
        (result["error"] or {}).get("code"),
        None if rendered is None else [u["text"] for u in rendered["utterances"]],
        len(callbacks),
    ) == (
        202,
        200,
        [target],
        "SUCCEEDED" if target == "000000000000Z" else "FAILED",
        None if target == "000000000000Z" else "NEW_SOURCE_REQUIRED",
        ["캐시를 도입하고 적용하겠습니다."] if target == "000000000000Z" else None,
        2,
    )


async def test_출처_생략_요청은_null로_재전달해도_같고_빈_대상은_충돌합니다(
    setup: Any, payload: Any
) -> None:
    client, model, callbacks, runs = setup
    accepted = await client.post(routes.URL, json=payload)
    original = await runs.load(parse_tsid(accepted.json()["runId"]))
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = None
    repeated = await client.post(routes.URL, json=payload)
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = []
    changed = await client.post(routes.URL, json=payload)
    restored = await runs.load(parse_tsid(accepted.json()["runId"]))
    assert (
        repeated.status_code,
        repeated.json()["runId"],
        repeated.json()["inputVersion"],
        changed.status_code,
        changed.json()["code"],
        restored == original,
        "speaker_source_segment_ids" in json.loads(restored.snapshot)["inputs"]["read"],
        len(callbacks),
        callbacks[0] == callbacks[1],
    ) == (
        200,
        accepted.json()["runId"],
        accepted.json()["inputVersion"],
        409,
        "MEETING_ANALYSIS_CONFLICT",
        True,
        False,
        2,
        True,
    )


async def test_종결_순서_출처_부재는_실패로_보관하고_같은_요청에서_승격하지_않습니다(
    setup: Any, payload: Any
) -> None:
    client, model, callbacks, runs = setup
    payload["inputs"]["read"]["applyOrderKnown"] = False
    accepted = await client.post(routes.URL, json=payload)
    repeated = await client.post(routes.URL, json=payload)
    stored = await runs.load(parse_tsid(accepted.json()["runId"]))
    payload["inputs"]["read"]["applyOrderKnown"] = True
    changed = await client.post(routes.URL, json=payload)
    assert (
        accepted.status_code,
        repeated.status_code,
        repeated.json()["regions"][0]["error"]["code"],
        json.loads(stored.snapshot)["inputs"]["read"]["apply_order_known"],
        model.messages,
        callbacks[0] == callbacks[1],
        changed.status_code,
    ) == (202, 200, "SOURCE_BINDING_UNAVAILABLE", False, [], True, 409)
