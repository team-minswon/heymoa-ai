"""dispatch 가 함께 받는 협력자 · 정책 · 시계 묶음입니다."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.deletion.deleted_notes import DeletedNoteRepository
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.application.interfaces.search.proposal_index import ProposalIndexWriter
from heymoa.application.interfaces.search.transcript_units import TranscriptUnitRepository
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.cycle import AttemptExecutor

__all__ = ["DispatchClocks", "DispatchPolicy", "DispatchPorts", "build_attempt_executor"]


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class DispatchPorts:
    """dispatch 가 부르는 바깥 협력자입니다.

    `endpoints` 가 `None` 이면 적용한 끝점 변화를 연결 워커에 넘기지 않습니다.
    """

    source: LiveSource
    runs: LiveRuns
    classifier: ContextClassifier
    writer: ApplyRequestWriter
    repository: LiveProgressRepository
    tokenizer: TokenCodec
    units: TranscriptUnitRepository
    index: ProposalIndexWriter
    deleted_notes: DeletedNoteRepository
    judge: PropositionJudge | None = None
    endpoints: RelationProgress | None = None


@dataclass(frozen=True, slots=True)
class DispatchPolicy:
    """dispatch 가 읽는 정책 값입니다.

    배치 게이트와 동시 실행 상한은 `lane.gate` · `lane.max_concurrency` 를 씁니다.
    `context_lines` 는 앞 맥락으로 볼 줄 수(`LiveContextPolicy.max_context_segments`)입니다.
    """

    lane: LiveLanePolicy
    judgement: JudgementPolicy
    context_lines: int


@dataclass(frozen=True, slots=True)
class DispatchClocks:
    """dispatch 가 읽는 시각 · 경과 시간과 run 열쇠를 만드는 함수입니다."""

    clock: Callable[[], datetime] = _utc_now
    monotonic: Callable[[], float] = time.perf_counter
    run_key_factory: Callable[[], Tsid] = new_tsid


def build_attempt_executor(
    ports: DispatchPorts, policy: DispatchPolicy, clocks: DispatchClocks
) -> AttemptExecutor:
    """묶음에서 시도를 돌리는 실행기를 만듭니다."""
    return AttemptExecutor(
        ports.runs,
        ports.classifier,
        ports.writer,
        ports.repository,
        ports.units,
        ports.index,
        ports.judge,
        policy.judgement,
        clocks.clock,
        clocks.monotonic,
        policy.lane,
        ports.endpoints,
        policy.context_lines,
        run_key_factory=clocks.run_key_factory,
    )
