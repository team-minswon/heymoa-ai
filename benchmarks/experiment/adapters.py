"""실험 자리마다 케이스를 읽고 하나씩 돌려 기록 한 줄을 냅니다.

**자리를 `if` 로 가르지 않습니다.** 실행기는 조건·계측·카세트·기록을 맡고, 무엇을 입력으로 읽어
무엇을 부르는지는 자리마다 여기 adapter 가 맡습니다. 새 자리는 adapter 하나와 `ADAPTERS` 한 줄입니다.
"""

import json
from collections.abc import AsyncGenerator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from langchain_core.callbacks import BaseCallbackHandler

from benchmarks.assembly import Subjects, subjects
from benchmarks.chat.case import ChatCase, load_cases
from benchmarks.chat.run import run_case
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin, TranscriptSession, load_sessions
from benchmarks.datasets.restore import to_transcript
from benchmarks.experiment.definition import Workflow
from benchmarks.server.responses import note_id_of
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["ADAPTERS", "Adapter", "Loaded", "RunContext"]

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Loaded[T]:
    """한 실험이 도는 케이스와 그것을 어디서 읽었는지입니다."""

    origin: str
    cases: tuple[tuple[str, T], ...]
    """케이스 id 와 케이스입니다. 이 순서로 돕니다."""


@dataclass(frozen=True, slots=True)
class RunContext:
    """조건 하나를 도는 동안 adapter 가 쓰는 것입니다."""

    experiment: str
    condition: str
    policies: Policies
    """조건의 덮어쓰기를 적용한 정책입니다."""

    models: ModelRegistry
    """카세트 transport 를 문 모델입니다. 계측도 그 transport 에 붙어 있습니다."""


class Adapter[T](Protocol):
    """자리 하나의 입력과 호출입니다.

    `rows` 는 케이스마다 기록 한 줄을 냅니다. **케이스가 터져도 줄을 냅니다** — `ok` 가 거짓이고
    `error` 에 무엇이 터졌는지 적습니다. 멈출지는 실행기가 정합니다.
    """

    def load(self, dataset: str, root: Path) -> Loaded[T]: ...

    def rows(self, loaded: Loaded[T], run: RunContext) -> AsyncGenerator[Row]: ...


class AnalysisAdapter:
    """회의 뒤 분석입니다. 전사 세션 하나가 케이스 하나입니다."""

    def load(self, dataset: str, root: Path) -> Loaded[TranscriptSession]:
        sessions = load_sessions(load_card(dataset, root=root), root=root)
        return Loaded(
            sessions.origin.value, tuple((each.session_id, each) for each in sessions.sessions)
        )

    async def rows(self, loaded: Loaded[TranscriptSession], run: RunContext) -> AsyncGenerator[Row]:
        sessions = tuple(session for _, session in loaded.cases)
        async with subjects(sessions, models=run.models, policies=run.policies) as built:
            for session_id, session in loaded.cases:
                row: Row = {
                    "condition": run.condition,
                    "case_id": session_id,
                    "workflow": Workflow.ANALYSIS.value,
                }
                yield row | await _analyze(built.analyzer, session, run)


async def _analyze(
    analyzer: TranscriptAnalyzer, session: TranscriptSession, run: RunContext
) -> Row:
    run_key = f"{run.experiment}-{run.condition}-{session.session_id}"
    try:
        result = await analyzer.analyze(to_transcript(session), run_key=run_key)
    except Exception as error:  # noqa: BLE001 — 무엇이 터졌든 기록에 남기고 계속합니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    return {
        "ok": True,
        "sections": {
            name: [{"content": item.content, "evidence": list(item.evidence)} for item in items]
            for name, items in result.sections.items()
        },
    }


class ChatAdapter:
    """채팅입니다. 케이스 JSON 하나가 여러 턴의 대화 하나입니다."""

    def load(self, dataset: str, root: Path) -> Loaded[ChatCase]:
        card = load_card(dataset, root=root)
        cases = load_cases(root / "samples" / card.name)
        return Loaded(Origin.SAMPLES.value, tuple(cases.items()))

    async def rows(self, loaded: Loaded[ChatCase], run: RunContext) -> AsyncGenerator[Row]:
        prompts = StaticPrompts(run.policies.prompt_fallbacks)
        for case_id, case in loaded.cases:
            row: Row = {
                "condition": run.condition,
                "case_id": case_id,
                "workflow": Workflow.CHAT.value,
            }
            yield row | await _chat(case, run, prompts)


async def _chat(case: ChatCase, run: RunContext, prompts: StaticPrompts) -> Row:
    try:
        turns = await run_case(
            case, policies=run.policies, models=run.models, prompts=prompts, callbacks=_no_callbacks
        )
    except Exception as error:  # noqa: BLE001 — 무엇이 터졌든 기록에 남기고 계속합니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    failed = [turn.failed for turn in turns if turn.failed]
    outcome: Row = {"ok": not failed, "turns": [asdict(turn) for turn in turns]}
    return outcome | {"error": failed[0]} if failed else outcome


def _no_callbacks() -> list[BaseCallbackHandler]:
    """실험은 관측 콜백을 안 붙입니다. 붙이면 실험 실행이 운영 trace 에 섞입니다."""
    return []


_BATCH_LINES = 6
"""실시간 배치 한 번의 줄 수입니다. `live_batching._MAX_LINES` 설명의 실측 최대치로 고정합니다 —
데이터셋의 확정 시각이 실제 발화 간격이 아니라 제품의 시간·토큰 문턱으로 배치를 자르지 못합니다."""


class LiveAdapter:
    """실시간 분류입니다. 회의 하나를 이어진 배치로 잘라 배치마다 제품 분류기를 부릅니다.

    **스모크 수준입니다.** 목 서버가 배치마다 데이터셋에서 스냅숏을 새로 만들어, 앞 배치가 낸 명제가
    다음 배치에 쌓이지 않습니다. 고침·철회처럼 명제 누적에 기대는 동작은 제품처럼 재지 못하고
    배치 산출·비용·토큰만 봅니다. 제품 cycle 루프를 옮기는 일은 따로입니다.
    """

    def load(self, dataset: str, root: Path) -> Loaded[TranscriptSession]:
        return AnalysisAdapter().load(dataset, root)

    async def rows(self, loaded: Loaded[TranscriptSession], run: RunContext) -> AsyncGenerator[Row]:
        sessions = tuple(session for _, session in loaded.cases)
        async with subjects(sessions, models=run.models, policies=run.policies) as built:
            for session_id, session in loaded.cases:
                row: Row = {
                    "condition": run.condition,
                    "case_id": session_id,
                    "workflow": Workflow.LIVE.value,
                }
                yield row | await _classify_session(built, session, run)


async def _classify_session(built: Subjects, session: TranscriptSession, run: RunContext) -> Row:
    sequences = sorted(line.sequence for line in session.utterances)
    batches = [
        await _classify(
            built,
            session,
            run,
            sequences[start],
            sequences[min(start + _BATCH_LINES, len(sequences)) - 1],
        )
        for start in range(0, len(sequences), _BATCH_LINES)
    ]
    errors = [batch["error"] for batch in batches if "error" in batch]
    outcome: Row = {"ok": not errors, "batches": batches}
    return outcome | {"error": errors[0]} if errors else outcome


async def _classify(
    built: Subjects, session: TranscriptSession, run: RunContext, first: int, last: int
) -> Row:
    batch: Row = {"from": first, "to": last}
    try:
        snapshot = await built.live_runs.load_snapshot(
            note_id_of(session), from_sequence=first, to_sequence=last
        )
        result = await built.classifier.classify(
            built.shortlist.mirror(snapshot),
            run_key=f"{run.experiment}-{run.condition}-{session.session_id}-{first}",
        )
    except Exception as error:  # noqa: BLE001 — 무엇이 터졌든 기록에 남기고 다음 배치로 갑니다.
        return batch | {"error": f"{type(error).__name__}: {error}"}
    return batch | {
        "changes": [_plain(change) for change in result.changes],
        "drops": len(result.drops),
        "raw_delta_count": result.raw_delta_count,
    }


def _plain(value: Any) -> Any:
    """기록에 쓸 수 있게 dataclass·열거형·식별자를 JSON 값으로 바꿉니다."""
    return json.loads(json.dumps(asdict(value), default=str, ensure_ascii=False))


ADAPTERS: dict[Workflow, Adapter[Any]] = {
    Workflow.ANALYSIS: AnalysisAdapter(),
    Workflow.CHAT: ChatAdapter(),
    Workflow.LIVE: LiveAdapter(),
}
"""실행기가 돌릴 수 있는 자리입니다. 여기 없는 자리는 띄우기 전 검사가 막습니다."""
