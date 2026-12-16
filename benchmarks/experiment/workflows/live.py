"""실시간 분류 workflow의 케이스 로더와 실행기입니다."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.assembly import Subjects, subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.live.ledger import ProposalLedger
from benchmarks.server.responses import note_id_of


def load_transcript_sessions(dataset: str, root: Path) -> CaseSet[TranscriptSession]:
    sessions = load_sessions(load_card(dataset, root=root), root=root)
    return CaseSet(
        sessions.origin.value, tuple((each.session_id, each) for each in sessions.sessions)
    )


class LiveAdapter:
    """회의를 배치로 잘라 분류하고 변경을 메모리 원장에 쌓습니다."""

    async def rows(self, cases: CaseSet[TranscriptSession], run: RunContext) -> AsyncGenerator[Row]:
        sessions = tuple(session for _, session in cases.cases)
        ledger = ProposalLedger()
        fed = ledger.open_proposals if run.settings.live.feed_proposals else None
        async with subjects(
            sessions, models=run.models, policies=run.policies, proposals=fed
        ) as built:
            gate = asyncio.Semaphore(run.settings.live.concurrent_sessions)

            async def one(session_id: str, session: TranscriptSession) -> Row:
                async with gate:
                    started = time.perf_counter()
                    outcome = await classify_session(built, ledger, session, run)
                    latency = (time.perf_counter() - started) * 1000
                return (
                    {
                        "condition": run.condition,
                        "case_id": session_id,
                        "workflow": Workflow.LIVE.value,
                    }
                    | outcome
                    | {"productive_latency_ms": latency}
                )

            # 회의끼리는 원장·선별 색인이 노트별로 갈려 겹쳐 돌려도 섞이지 않습니다. 끝난 순서대로 냅니다.
            tasks = [asyncio.create_task(one(*case)) for case in cases.cases]
            try:
                for finished in asyncio.as_completed(tasks):
                    yield await finished
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)


async def classify_session(
    built: Subjects, ledger: ProposalLedger, session: TranscriptSession, run: RunContext
) -> Row:
    sequences = sorted(line.sequence for line in session.utterances)
    # 데이터셋 시각으로 제품의 시간·토큰 문턱을 흉내 낼 수 없어 고정 줄 수로 자릅니다.
    size = run.settings.live.batch_lines
    batches = [
        await _classify(
            built,
            ledger,
            session,
            run,
            sequences[start],
            sequences[min(start + size, len(sequences)) - 1],
        )
        for start in range(0, len(sequences), size)
    ]
    errors = [batch["error"] for batch in batches if "error" in batch]
    outcome: Row = {
        "ok": not errors,
        "batches": batches,
        "ledger": {"approximate": True, "fed": run.settings.live.feed_proposals},
    }
    return outcome | {"error": errors[0]} if errors else outcome


_BATCH_ATTEMPTS = 3
"""실패한 배치를 다시 드는 횟수입니다. 운영은 실패 구간을 백오프로 끝없이 다시 처리하므로(`live.reprocess_backoff_seconds`),
한 번 실패로 회의 전체를 빼면 배치가 많은 긴 회의만 빠집니다."""


async def _classify(
    built: Subjects,
    ledger: ProposalLedger,
    session: TranscriptSession,
    run: RunContext,
    first: int,
    last: int,
) -> Row:
    batch: Row = {"from": first, "to": last}
    note_id = note_id_of(session)
    for attempt in range(_BATCH_ATTEMPTS):
        try:
            snapshot = await built.live_runs.load_snapshot(
                note_id, from_sequence=first, to_sequence=last
            )
            result = await built.classifier.classify(
                built.shortlist.mirror(snapshot),
                run_key=f"{run.experiment}-{run.condition}-{session.session_id}-{first}"
                + (f"-{attempt}" if attempt else ""),
            )
            touched = ledger.apply_changes(note_id, result.changes, from_sequence=first)
            break
        except Exception as error:  # noqa: BLE001 — 실패를 이 배치에 가두고 다음 배치로 갑니다.
            if attempt + 1 == _BATCH_ATTEMPTS:
                return batch | {
                    "error": f"{type(error).__name__}: {error}",
                    "attempts": attempt + 1,
                }
    return batch | {
        "changes": [
            record_value(change) | {"proposal_ids": [str(each) for each in ids]}
            for change, ids in zip(result.changes, touched, strict=True)
        ],
        "drops": len(result.drops),
        "raw_delta_count": result.raw_delta_count,
        "proposals": [record_value(head) for head in ledger.proposals(note_id)],
    }


def record_value(value: Any) -> Any:
    """원장 값의 dataclass·enum·TSID를 기록 JSON과 같은 값으로 바꿉니다."""
    return json.loads(json.dumps(asdict(value), default=str, ensure_ascii=False))
