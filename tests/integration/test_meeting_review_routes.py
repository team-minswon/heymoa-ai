import json
from copy import deepcopy
from typing import Any

import httpx
import pytest

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid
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
from tests.unit.presentation.meeting_analysis import test_review_wire as wire

factory = routes.factory
payload = wire.payload
reviewed_payload = wire.reviewed_payload


class _Progress:
    boundary = 1

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        if self.boundary == 0:
            return AnalysisProgress(None, ())
        return AnalysisProgress(
            LiveProgress(note_id, 1, 1),
            (AnalysisAttempt(Tsid(300), note_id, 1, 1, AttemptStatus.PROCESSED),),
        )


@pytest.fixture
async def setup(factory: Any, reviewed_payload: Any) -> Any:
    reviewed_payload["requestedRegions"] = ["RELATIONS"]
    model = Model(
        {"contexts": [], "relations": []}, replies={"AssignmentOutput": {"assignments": []}}
    )
    callbacks: list[bytes] = []
    runs = PgMeetingRuns(factory)
    progress = _Progress()

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = MeetingExecution(
            runs,
            PgSingleFlight(factory.kw["bind"]),
            MeetingGeneration(
                MeetingReadinessCheck(progress),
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
            yield client, model, callbacks, runs, progress


async def test_검토_관계는_검토_참조로_보관하고_같은_REVIEW_참조로_재전달합니다(
    setup: Any, reviewed_payload: Any
) -> None:
    """모델은 라벨(D1·T1)만 적고 revision 은 코드가 검토 항목의 현재 값에서 꺼냅니다. 옛 revision 을
    적을 자리가 출력에 없으므로 '옛 revision 거절' 케이스는 사라졌습니다(APP-579)."""
    client, model, callbacks, runs, progress = setup
    inputs = reviewed_payload["inputs"]
    edited = inputs["reviewSnapshot"]["items"][0]
    edited.update(content="편집 후 결정", originalProposalRef=inputs["proposals"][0]["reference"])
    excluded = {**deepcopy(edited), "included": False, "content": "제외한 항목"}
    excluded["reference"]["itemId"] = "0000000000100"
    added = {**deepcopy(edited), "kind": "ACTION_ITEM", "originalProposalRef": None}
    added["reference"] = {"type": "REVIEW", "itemId": "0000000000101", "revision": 1}
    inputs["reviewSnapshot"]["items"] = [excluded, edited, added]
    model.output = {
        "contexts": [],
        "executes": [
            {
                "decision": 1,
                "action_item": 1,
                "judgment": "PROPOSED",
                "reason": "결정의 실행입니다.",
                "citations": [1],
            }
        ],
        "background": [],
        "resolves": [],
        "explains": [],
        "responds_to": [],
        "belongs_to": [],
        "reports_progress": [],
        "supports_decision": [],
    }
    accepted = await client.post(routes.URL, json=reviewed_payload)
    repeated = await client.post(routes.URL, json=reviewed_payload)
    stored = await runs.load(parse_tsid(accepted.json()["runId"]))
    outcome = json.loads(callbacks[-1])["regions"][0]
    rendered = [
        item
        for group in json.loads(model.sent["RelationOutput"][-1].content)["proposals"].values()
        for item in group
    ]
    expected = [edited["reference"], added["reference"]]
    actual = (
        [outcome["result"]["relations"][0][key] for key in ("source", "target")]
        if outcome["status"] == "SUCCEEDED"
        else outcome["error"]["code"]
    )
    assert (
        repeated.status_code,
        actual,
        len(callbacks),
        callbacks[0] == callbacks[1],
        len(json.loads(stored.snapshot)["inputs"]["review"]["items"]),
        [(p["content"], p["original_source_only"] is None) for p in rendered],
    ) == (200, expected, 2, True, 3, [("편집 후 결정", False), ("편집 후 결정", True)])


async def test_빈_전사의_사람_추가_항목은_빈_회의_결과로_사라지지_않습니다(
    setup: Any, reviewed_payload: Any
) -> None:
    client, model, callbacks, runs, progress = setup
    inputs = reviewed_payload["inputs"]
    inputs.update(proposals=[], utterances=[], speakers=[])
    inputs["read"].update(boundarySequence=0, applies=[])
    item = inputs["reviewSnapshot"]["items"][0]
    item["citations"] = []
    progress.boundary = 0
    model.output = {
        "contexts": [
            {
                "proposal": "D1",
                "explanation": "전사 근거가 없어 확인이 필요합니다.",
                "citations": [],
                "judgment": "UNCERTAIN",
            }
        ],
        "executes": [],
        "background": [],
        "resolves": [],
        "explains": [],
        "responds_to": [],
        "belongs_to": [],
        "reports_progress": [],
        "supports_decision": [],
    }
    await client.post(routes.URL, json=reviewed_payload)
    outcome = json.loads(callbacks[0])["regions"][0]
    assert (
        outcome["status"],
        [context["proposal"] for context in outcome["result"]["contexts"]],
        bool(model.messages),
    ) == ("SUCCEEDED", [item["reference"]], True)


async def test_검토본이_바뀌면_이전_관계_성공을_부분_재생성에_재사용하지_않습니다(
    setup: Any, reviewed_payload: Any
) -> None:
    client, model, callbacks, runs, progress = setup
    accepted = await client.post(routes.URL, json=reviewed_payload)
    original = await runs.load(parse_tsid(accepted.json()["runId"]))
    reviewed_payload.update(
        requestId=str(new_tsid()),
        previousRunId=accepted.json()["runId"],
        requestedRegions=["EVALUATION"],
    )
    reviewed_payload["callbackUrl"] = (
        "https://server.test/internal/v1/callbacks/meeting-analyses/"
        + reviewed_payload["requestId"]
    )
    reviewed_payload["inputs"]["reviewSnapshot"]["items"][0]["included"] = False
    rejected = await client.post(routes.URL, json=reviewed_payload)
    assert (
        rejected.status_code,
        rejected.json().get("code"),
        len(callbacks),
        await runs.load(original.run_id) == original,
    ) == (409, "MEETING_ANALYSIS_CONFLICT", 1, True)
