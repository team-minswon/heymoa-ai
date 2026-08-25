from dataclasses import replace
from typing import Any, cast

import pytest
from langchain_core.exceptions import OutputParserException
from tests.doubles.live_context import FakeLiveProgressRepository
from tests.unit.application.live.dispatch.data import (
    NOTE,
    NOW,
    RUN,
    _Clock,
    _page,
    _RunKeys,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import _PagingSource, _ScriptedRuns, _service

from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.agent.live.classifier import LiveContextClassifier

pytestmark = pytest.mark.asyncio


class _ParserFailingGraph:
    def __init__(self) -> None:
        self.run_keys: list[str] = []

    async def ainvoke(self, state: dict[str, Any], *, config: object) -> None:
        del config
        self.run_keys.append(cast(str, state["run_key"]))
        raise OutputParserException("structured output parsing failed")


class _NoopModelObserver:
    def completed(self, **values: object) -> None:
        del values

    def failed(self, **values: object) -> None:
        del values


async def test_production_classifier의_parser_failure는_같은_runKey_retry에_누적됩니다() -> None:
    graph = _ParserFailingGraph()
    classifier = cast(Any, LiveContextClassifier.__new__(LiveContextClassifier))
    classifier._graph = graph
    classifier._callbacks = list
    classifier._model_observer = _NoopModelObserver()
    classifier._model_version = "model-v1/low"
    classifier._monotonic = lambda: 0.0
    repository = FakeLiveProgressRepository()
    run_keys = _RunKeys(RUN)
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    service = _service(
        source=_PagingSource(_page().segments, boundary=1),
        runs=_ScriptedRuns(snapshots=[snapshot, snapshot]),
        classifier=classifier,
        repository=repository,
        run_keys=run_keys,
        clock=_Clock(*([NOW] * 6)),
    )

    await service.tick()
    await service.tick()

    attempt = repository.attempts[NOTE]
    assert attempt.status is AttemptStatus.RETRYABLE_FAILURE
    assert attempt.retry_count == 2
    assert run_keys.calls == 1
    assert graph.run_keys == [RUN.to_string(), RUN.to_string()]
