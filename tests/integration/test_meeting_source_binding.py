import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.live.dispatch import LiveProgressDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttemptDto, AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.run import MeetingRunConflictError
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.policies.meeting_analysis import ReadinessWaitPolicy
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.application.services.meeting_analysis.meeting_readiness_service import (
    MeetingReadinessService,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.relation_refinement_graph import LangGraphRelationRefiner
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request
from tests.doubles.ports import EmptyAgendas, EmptyProjects, idle_indexing
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

factory = storage.factory
database = storage.database
ORIGINS = TrustedOrigins.of(("https://server.test",), "internal-token")


@pytest.fixture
def payload() -> Any:
    return json.loads(
        (Path(__file__).parents[1] / "fixtures/meeting_analysis/request.json").read_text()
    )


def _request(payload: Any) -> MeetingAnalysisRequestDto:
    return meeting_analysis_request(payload, ORIGINS)


class _Progress:
    async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
        return AnalysisProgressDto(
            LiveProgressDto(note_id, 1, 1),
            (AnalysisAttemptDto(Tsid(300), note_id, 1, 1, AttemptStatus.PROCESSED),),
        )


@pytest.fixture
async def setup(database: TransactionRunner, factory: Any, payload: Any) -> Any:
    payload["requestedRegions"] = ["RELATIONS"]
    model = Model(
        {"parents": [], "challenges": []},
        replies={"AssignmentOutput": {"assignments": []}},
    )
    generator = build(model)
    callbacks: list[bytes] = []
    runs = MeetingAnalysisRunDao(database)

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = MeetingExecutionService(
            runs,
            LangGraphMeetingGeneration(
                MeetingGenerationService(
                    MeetingReadinessService(
                        _Progress(), ReadinessWaitPolicy(timeout_seconds=0, interval_seconds=1)
                    ),
                    generator,
                    result_version_factory=new_tsid,
                    relations=LangGraphRelationsDrafts(
                        generator,
                        LangGraphRelationRefiner(
                            generator,
                            load_policies().relations,
                            load_policies().meeting_analysis.relation_refinement,
                        ),
                        EmptyProjects(),
                        3,
                    ),
                    agendas=AgendaRoute(EmptyAgendas(), False, lambda _run, _summary: None),
                )
            ),
            HttpMeetingResultNotifier(remote),
            identifier_factory=new_tsid,
            input_version_factory=input_version,
            indexing=idle_indexing(),
            indexing_timeout_seconds=1.0,
            lease_seconds=RUN_LEASE,
        )
        yield service, model, callbacks, runs


@pytest.mark.parametrize("target", ["000000000000Z", "0000000000999"])
async def test_화자_대상_검증을_통과한_원본만_모델에_전달하고_실행에_보관합니다(
    setup: Any, payload: Any, target: str
) -> None:
    service, model, callbacks, runs = setup
    payload["inputs"]["read"].update(
        transcriptRevision=None,
        speakerRevision=None,
        speakerSourceRevision=None,
        speakerSourceSegmentIds=[target],
    )
    terminal = await service.execute(_request(payload))
    stored = await runs.find_by_id(terminal.run_id)
    links = model.sent.get("LinksOutput")
    rendered = (
        next(m.content for m in links if m.type == "human").split("[근거 발화]\n")[1]
        if links
        else None
    )
    [result] = terminal.results
    assert (
        json.loads(stored.snapshot)["inputs"]["read"].get("speaker_source_segment_ids"),
        None if result.failure is None else result.failure.code,
        None if rendered is None else [line.split(": ", 1)[1] for line in rendered.splitlines()],
        len(callbacks),
    ) == (
        [target],
        None if target == "000000000000Z" else "NEW_SOURCE_REQUIRED",
        ["캐시를 도입하고 적용하겠습니다."] if target == "000000000000Z" else None,
        1,
    )


async def test_출처_생략_요청은_null로_재전달해도_같고_빈_대상은_충돌합니다(
    setup: Any, payload: Any
) -> None:
    service, model, callbacks, runs = setup
    accepted = await service.execute(_request(payload))
    original = await runs.find_by_id(accepted.run_id)
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = None
    repeated = await service.execute(_request(payload))
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = []
    with pytest.raises(MeetingRunConflictError):
        await service.execute(_request(payload))
    restored = await runs.find_by_id(accepted.run_id)
    assert (
        repeated.run_id,
        repeated.input_version,
        restored == original,
        "speaker_source_segment_ids" in json.loads(restored.snapshot)["inputs"]["read"],
        len(callbacks),
        callbacks[0] == callbacks[1],
    ) == (accepted.run_id, accepted.input_version, True, False, 2, True)


async def test_종결_순서_출처_부재는_실패로_보관하고_같은_요청에서_승격하지_않습니다(
    setup: Any, payload: Any
) -> None:
    service, model, callbacks, runs = setup
    payload["inputs"]["read"]["applyOrderKnown"] = False
    accepted = await service.execute(_request(payload))
    repeated = await service.execute(_request(payload))
    stored = await runs.find_by_id(accepted.run_id)
    payload["inputs"]["read"]["applyOrderKnown"] = True
    with pytest.raises(MeetingRunConflictError):
        await service.execute(_request(payload))
    [result] = repeated.results
    assert (
        result.failure is not None and result.failure.code,
        json.loads(stored.snapshot)["inputs"]["read"]["apply_order_known"],
        model.messages,
        callbacks[0] == callbacks[1],
    ) == ("SOURCE_BINDING_UNAVAILABLE", False, [], True)
