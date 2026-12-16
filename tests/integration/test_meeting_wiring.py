import json
from dataclasses import replace
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.dto.meeting_analysis.run import MeetingRunStatus
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.policies.loading import load_languages, load_policies
from heymoa.infrastructure.runtime.lanes.meeting_analysis import (
    build_meeting_analysis,
)
from tests.doubles.assembly import _FixedRegistry
from tests.doubles.database import registry_for
from tests.doubles.ports import Search, UnreachableProjects
from tests.integration import test_meeting_analysis_runs as storage

factory = storage.factory
database = storage.database
meeting = storage.meeting
job = storage.job


async def test_실제_조립은_빈_회의를_보관하고_동일_결과를_재전달합니다(
    database: TransactionRunner, factory: Any, job: Any
) -> None:
    inputs = replace(
        job.inputs,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(job.inputs.read, boundary_sequence=0, applies=()),
    )
    request = MeetingAnalysisRequestDto(
        job.request_id, inputs, job.requested, job.callback, KnowledgeReaderDto(Tsid(1), Tsid(2))
    )
    callbacks: list[bytes] = []

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    policies = load_policies()
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
        service = build_meeting_analysis(
            policies,
            registry_for(database, None),
            client,
            _FixedRegistry(None),
            Search(),  # type: ignore[arg-type]
            UnreachableProjects(),
            Search(),  # type: ignore[arg-type]
            languages={
                language: (bundle, StaticPrompts(bundle.prompt_fallbacks))
                for language, bundle in load_languages().items()
            },
        )
        assert (await service.accept(request)).status is MeetingRunStatus.ACCEPTED
        terminal = await service.execute(request)
        assert terminal.status is MeetingRunStatus.TERMINAL
        assert await service.accept(request) == terminal
        assert await service.execute(request) == terminal
    [*progress, first, again] = [json.loads(body) for body in callbacks]
    assert {body["status"] for body in progress} <= {"RUNNING"}
    assert first == again and first["status"] == "TERMINAL"
