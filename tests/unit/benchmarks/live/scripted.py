"""실시간 adapter 를 대본대로 답하는 분류기로 돌려 기록 행을 만듭니다.

목 서버·제품 wire 파싱·원장·기록 모양은 실제 것을 지나고, 모델만 대본이 대신합니다.
"""

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from benchmarks.assembly import subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.live import classify_session
from benchmarks.live.ledger import ProposalLedger
from heymoa.application.dto.live import (
    ChangeDto,
    ChangeResultDto,
    CitationDto,
    LiveSnapshotDto,
    ProposalDto,
)
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.paths import DATASETS

__all__ = [
    "LIVE_DATASET",
    "LIVE_SESSIONS",
    "Script",
    "ScriptedClassifier",
    "answer",
    "cite",
    "create",
    "run_session",
    "session_named",
    "update",
]

LIVE_DATASET = "synthetic-live-meetings-22"
LIVE_SESSIONS = load_sessions(load_card(LIVE_DATASET, root=DATASETS), root=DATASETS).sessions

type Script = Callable[[LiveSnapshotDto], tuple[ChangeDto, ...]]


def session_named(session_id: str) -> TranscriptSession:
    return next(session for session in LIVE_SESSIONS if session.session_id == session_id)


class ScriptedClassifier(ContextClassifier):
    """배치마다 대본이 낸 변경을 돌려줍니다. 스냅숏이 실어 온 명제 수를 셉니다."""

    def __init__(self, script: Script) -> None:
        self.seen: list[int] = []
        self._script = script

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> Any:
        self.seen.append(len(snapshot.proposals))
        changes = self._script(snapshot)
        return SimpleNamespace(changes=changes, drops=(), raw_delta_count=len(changes))


async def run_session(session: TranscriptSession, classifier: ScriptedClassifier) -> Row:
    ledger = ProposalLedger()
    models = ModelRegistry(
        "benchmark", "http://gateway.benchmark", timeout_seconds=1.0, providers=("openai",)
    )
    settings = SimpleNamespace(live=SimpleNamespace(batch_lines=6, feed_proposals=True))
    run: Any = SimpleNamespace(experiment="live-ledger", condition="baseline", settings=settings)
    async with subjects(LIVE_SESSIONS, models=models, proposals=ledger.open_proposals) as built:
        return await classify_session(replace(built, classifier=classifier), ledger, session, run)


def cite(
    snapshot: LiveSnapshotDto, sequence: int, role: CitationRole = CitationRole.SUPPORTS
) -> CitationDto:
    """배치나 앞 맥락에서 그 번호의 발화를 인용합니다."""
    line = next(line for line in (*snapshot.window, *snapshot.batch) if line.sequence == sequence)
    return CitationDto(line, role)


def create(kind: ProposalKind, content: str, *citations: CitationDto) -> ChangeDto:
    return ChangeDto(0, Operation.CREATE, None, kind, content, citations)


def update(
    operation: Operation, target: ProposalDto, *citations: CitationDto, content: str | None = None
) -> ChangeDto:
    return ChangeDto(0, operation, target, None, content, citations)


def answer(target: ProposalDto, *results: tuple[ProposalKind, str, CitationDto]) -> ChangeDto:
    """질문에 답하는 RESOLVE 입니다."""
    answers = tuple(
        ChangeResultDto(index, kind, content, (citation,))
        for index, (kind, content, citation) in enumerate(results)
    )
    return ChangeDto(0, Operation.RESOLVE, target, None, None, (), answers)
